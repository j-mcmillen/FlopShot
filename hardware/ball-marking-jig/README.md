# Ball marking jig

This folder contains the print files for the ball marking jig.
The jig is a 3D-printed shell that goes around a golf ball. It has 24 holes for a paint marker.
You use it to put a known pattern of dots on a ball. The software uses the dots to find the orientation of the ball.
The jig has four printed parts: half A, half B and two clips.

![The jig with a ball and the two clips](ball-marking-jig-assembly.png)

## Status

The owner printed the two halves and the clips of revision 1.
The clips of revision 1 were too tight: they went on the ears, but they did not come off (20 December 2026).
The clip of revision 2 replaces them. It is designed and checked by the script.
The owner printed the first clip of revision 2 (23 December 2026). The grip of the two ridges was good. The two ramps on the sides were a little too tight around the ears.
The clip of revision 2 in this folder has two guides in place of the ramps, with 0.4 mm of space on each side of the ears. No person printed the clip with the guides.
The clip of revision 2 fits the halves of revision 1. The halves did not change: print only the two clips again.
The width of the marker nib (2 mm) is an assumption. The marker is ordered. No person measured the nib.
The dot pattern is pattern A1. The analysis uses it. The selection is provisional (see "Pattern status").

## Parts that the jig is made for

| Part | Value | Source |
| --- | --- | --- |
| Ball | Diameter 42.67 mm. Real balls are 42.67 mm to approximately 42.8 mm. | Smallest permitted golf ball |
| Marker | Liquitex Professional paint marker, Fine, chisel nib 2 mm, water-based acrylic, carbon black (PBk7). Pump action. | Seller. The nib width is not measured. |
| Printer | Bambu Lab P1S, nozzle 0.4 mm | - |
| Cameras | They see the ball at 850 nm. The ball image is 81 to 114 pixels in diameter. A dot of 3.5 mm is approximately 7 to 9 pixels. | [System overview](../../docs/system-overview.md) |

## Files

| File | Contents |
| --- | --- |
| `ball-marking-jig-half-a.stl` | Half A, in the print orientation: split face on the bed, dome up. Ear at longitude 0 has a hole of 2.5 mm. |
| `ball-marking-jig-half-b.stl` | Half B, in the print orientation: split face on the bed, dome up. No hole in the ears. |
| `ball-marking-jig-clip-r2.stl` | The clip, revision 2, on its side. Print two. |
| `ball-marking-jig-assembly.step` | Both halves in the ball frame, a ball of 42.67 mm and the two clips, for a CAD program |
| `dot-pattern-a1.json` | The dot pattern. The script reads it. |
| `ball-marking-jig-assembly.png` | The assembly |
| `ball-marking-jig-half-a-outside.png`, `ball-marking-jig-half-b-outside.png` | Each half from the outside, with the dot numbers and the ears |
| `ball-marking-jig-section.png` | Cross-section through a dot hole and a pad, with the standoff, the seat lip and the dimensions |
| `ball-marking-jig-clip-r2.png` | Two sections of the clip on the ears |
| `make_ball_marking_jig.py` | Python script that makes all the files above and does the checks |

![Half A from the outside](ball-marking-jig-half-a-outside.png)

![Half B from the outside](ball-marking-jig-half-b-outside.png)

The picture of half B shows the part as it is on the print bed. This is the ball frame turned 180 degrees about the X axis. Thus the dots of half B show as a mirror image of the ball frame, seen from below.

## Ball frame

- The origin is the centre of the ball. +Z is the pole of half A. The split plane of the jig is Z = 0.
- Latitude is the angle from the split plane. Half A has the dots with a positive latitude. Half B has the dots with a negative latitude.
- Longitude is the angle about +Z from +X.
- The ears are at longitude 0 and longitude 150 on each half. The two halves go together in one orientation only: the ears must be on the ears.

## Dimensions

![Cross-section of the jig](ball-marking-jig-section.png)

| Dimension | Value | Name in the script |
| --- | --- | --- |
| Ball | Diameter 42.67 mm (radius 21.335 mm) | `BALL_D` |
| Contact surfaces (seat lip and pads) | Radius 21.435 mm: 0.10 mm from the ball | `PAD_CLEARANCE` |
| Inside of the shell | Radius 21.835 mm: 0.5 mm from the ball | `STANDOFF` |
| Shell thickness | 1.8 mm (outside radius 23.635 mm) | `WALL` |
| Seat lip | On the inside, from the split plane to latitude 5 degrees, on each half. It centres the ball. | `LIP_LAT` |
| Pads | 4 on each half, at latitude 40 degrees, angular radius 4 degrees | `PAD_LAT`, `PAD_R` |
| Pad longitudes, half A | 89.5, 186.0, 281.0, 345.5 degrees | Selected by the script |
| Pad longitudes, half B | 79.5, 143.0, 284.5, 342.5 degrees | Selected by the script |
| Pole window | Open above latitude 70 degrees: diameter 16.2 mm at the outside | `POLE_WINDOW_LAT` |
| Flange | 3.0 mm wide outside the shell (outside diameter 53.27 mm), 2.0 mm thick | `FLANGE_W`, `FLANGE_T` |
| Ears | At longitude 0 and 150 degrees. 10.0 mm wide, 8.0 mm beyond the flange, 2.0 mm thick. | `EAR_LONS`, `EAR_W`, `EAR_REACH`, `EAR_T` |
| Mark of half A | Hole of 2.5 mm in the ear at longitude 0 of half A only | `MARK_HOLE_D` |
| Small dot hole | 3.5 mm at the inside surface, 4.77 mm at the outside surface | Pattern file |
| Large dot hole | 5.5 mm at the inside surface, 6.76 mm at the outside surface | Pattern file |
| Dot holes | Radial cones: the axis goes through the centre of the ball. Half-angle 20 degrees, wider to the outside. | `HOLE_HALF_ANGLE` |
| Clip, revision 2 | 17.2 mm long x 7.4 mm x 15.0 mm wide. Two spring arms 1.4 mm thick. See "The clip". | `CLIP_W`, `CLIP_ARM_T`, `CLIP_GRIP`, `CLIP_GAP_EXTRA` |
| Size of each half | 67.1 mm x 53.3 mm x 22.2 mm | - |

- The ball touches the jig only at the seat lip and at the pads. Near a hole, the shell is 0.5 mm from the ball. Thus wet paint does not touch the shell and does not go under it.
- The script selects the pad longitudes. Each pad is as far as possible from the holes. The gap between two adjacent pads is not more than 150 degrees. The pad edges are 9.5 degrees or more from the hole edges.
- The hole edges are 1.2 mm or more from the seat lip, the flange, the pole window, the pads and the other holes (along the surface). The smallest distance is 1.67 mm (dot 9 to the flange).

## The clip

![Two sections of the clip on the ears](ball-marking-jig-clip-r2.png)

The clip of revision 1 was a box with a pocket. The pocket was 0.15 mm higher and 0.3 mm wider than the stacked ears. A printed pocket is usually smaller than the model and a printed ear is usually wider near the print bed. This is the probable cause of the tight fit (no person measured the parts). The clip also had no surface to pull on.

The clip of revision 2 is a spring clip:

- **Two spring arms** hold the two stacked ears. The gap between the arms is 4.6 mm: 0.3 mm of clearance on each side of the stack of 4.0 mm.
- **A ridge** near the tip of each arm makes the gap 3.6 mm. Thus each arm bends 0.2 mm on the stack and clamps the ears. A thicker stack bends the arms more. It does not jam.
- **A tongue with two guides** is between the arms. When you push the clip on, the tips of the ears stop on the flat face of the tongue. One guide is on each side of the ears. At the tongue, the space between the guides is 10.8 mm: 0.4 mm on each side of an ear of 10.0 mm. The guides keep the ears of half A on the ears of half B. The halves can move 0.4 mm or less to each side at the ears. This is approximately 0.25 mm at the surface of the ball.
- The guide faces open to the mouth at 45 degrees (15.0 mm at the start of the guides, 2.1 mm before the tongue). Thus the ears go in easily and the top guide prints without support.
- The first clip of revision 2 had ramps that touched the corners of the ear tips with no space. On the printed parts this was too tight.
- The tongue is not attached to the arms (a slot of 0.8 mm on each side). Thus it does not make the arms stiff.
- **A pull tab** is behind the clip: a neck 4.0 mm thick and a head 7.4 mm thick. Hold the head to pull the clip off.
- The clip stops on the tongue. The tips of the arms stay 0.8 mm from the flange.

A calculation for PLA (modulus 3000 MPa, arm length 9.5 mm): each arm pushes with approximately 6 N and the stress at the root of the arm is approximately 14 MPa. For PETG the values are approximately two thirds of these. This is a calculation. No person measured the force.

If you look at the model in a CAD program, each ridge is 0.2 mm inside an ear. The model does not bend the arms.

## Print

1. Use PLA or PETG. The colour is not important.
2. Put each half with the split face on the print bed. The dome points up. Supports are not necessary.
3. Put each clip on its side, as it is in the file: the profile with the two arms is on the print bed. Do not turn it. In this orientation the layers follow the arms, and the arms can bend without a break between the layers. Supports are not necessary. Do not use a brim: a brim closes the slots.
4. Use a nozzle of 0.4 mm and a layer height of 0.2 mm.
5. Use 3 perimeters or more. The shell is 1.8 mm thick: with 4 perimeters, the shell is solid.
6. Print two clips.

The inside of the dome has an overhang that becomes larger to the top. It is 70 degrees from the vertical at the edge of the pole window. This is the largest overhang of the parts. The inside surface does not touch the ball, thus a small sag there is acceptable. The pads and the dot holes have an overhang of not more than 62 degrees.

## Use

1. Clean the ball with isopropyl alcohol. Let it dry. Do not touch the surface with your fingers after this step.
2. Put half B on a table with the split face up. Put the ball into half B.
3. Put half A on half B. Turn half A until its ears are on the ears of half B. The hole in one ear is on half A.
4. Push a clip on each pair of ears until it stops. The clip stops when the tips of the ears touch the tongue in the clip. The ears are then between the two guides. The clip does not touch the flange.
5. Prime the marker on a piece of scrap paper until the nib is wet. Do not prime the marker in a hole.
6. Put the nib into a hole until it touches the ball. Fill the circle at the bottom of the hole. Do not pump the nib in a hole. Too much paint can go between the ball and the shell.
7. Do step 6 for each hole. Turn the jig as necessary.
8. Let the paint dry before you remove the halves.
9. Remove the two clips: hold the head of the pull tab and pull the clip straight off, away from the ball. Lift half A straight up.
10. Push the ball out of half B through the pole window.
11. Let the dots dry fully before the first shot.

**CAUTION: DO NOT REMOVE HALF A WHEN THE PAINT IS WET. A HALF THAT MOVES ON THE BALL CAN MAKE A SMEAR.**

## Dot table

The table gives pattern A1. The size is the diameter of the dot in mm. The file `dot-pattern-a1.json` has the same values and the unit vectors.

| Dot | Half | Latitude (degrees) | Longitude (degrees) | Size |
| --- | --- | --- | --- | --- |
| 1 | A | +19.9 | -174.0 | small (3.5) |
| 2 | A | +36.4 | -147.9 | large (5.5) |
| 3 | A | +56.1 | -124.6 | small (3.5) |
| 4 | A | +28.2 | -95.6 | small (3.5) |
| 5 | A | +45.1 | -51.3 | large (5.5) |
| 6 | A | +27.1 | -34.8 | small (3.5) |
| 7 | A | +44.2 | +13.2 | large (5.5) |
| 8 | A | +36.5 | +40.4 | small (3.5) |
| 9 | A | +14.7 | +43.6 | small (3.5) |
| 10 | A | +27.7 | +69.0 | large (5.5) |
| 11 | A | +36.0 | +127.6 | large (5.5) |
| 12 | A | +16.2 | +150.1 | small (3.5) |
| 13 | B | -47.4 | -158.7 | small (3.5) |
| 14 | B | -34.5 | -118.9 | small (3.5) |
| 15 | B | -55.2 | -90.7 | small (3.5) |
| 16 | B | -52.3 | -55.4 | small (3.5) |
| 17 | B | -27.5 | -52.0 | small (3.5) |
| 18 | B | -23.1 | -9.2 | small (3.5) |
| 19 | B | -50.2 | +13.7 | small (3.5) |
| 20 | B | -40.2 | +55.6 | small (3.5) |
| 21 | B | -16.4 | +61.0 | small (3.5) |
| 22 | B | -38.5 | +111.3 | small (3.5) |
| 23 | B | -16.8 | +161.8 | small (3.5) |
| 24 | B | -39.0 | +170.2 | large (5.5) |

The pattern has 24 dots: 12 on half A and 12 on half B, 18 small and 6 large. The spacing is not equal on purpose. Thus the software can find one orientation of the ball only.

## Checks on the first print

| Check | Procedure | Satisfactory result | If the result is not satisfactory |
| --- | --- | --- | --- |
| Ball fit | Put a ball into half B. Put half A on it and push the clips on. | The ball goes in by hand. It does not move in the jig. | Ball too tight: increase `PAD_CLEARANCE` (for example 0.15). Ball loose: decrease it (for example 0.05). |
| Clip fit | Push a clip on the stacked ears until it stops. Then pull it off by the pull tab. | The clip goes on and comes off by hand. It stays in position. The halves do not move. | Clip loose: increase `CLIP_GRIP` (for example 0.6). Clip too tight: decrease it (for example 0.2). Guides too tight on the sides of the ears: increase `CLIP_GUIDE_FIT` (for example 0.6). Halves move too much: decrease it. Slots closed at the print bed: decrease the first layer expansion in the slicer, or decrease `CLIP_TONGUE_T`. |
| Nib reach | Put the nib into a small hole (3.5 mm). | The nib touches the ball and can fill the circle. | See "If the nib is not 2 mm". |
| Low holes near the ears | Put the nib into dots 12, 18 and 23. | The marker body does not hit a clip or an ear. | Tilt the marker up in the hole. |
| Paint | Mark one ball. Remove the jig after the paint is dry. | The dots are round. No paint is on the ball outside the dots. | Use less paint. Do not pump the nib in a hole. |

## Pattern status

- The analysis uses pattern A1 with the nominal dot positions (decision of the owner, 17 December 2026). The selection is provisional until the infrared examination (issue #134). [The ball marking pattern](../../software/docs/ball-marking-pattern.md) gives the comparison.
- No person did the infrared test of the paint. The cameras see the ball at 850 nm. Make sure that the dots are dark at 850 nm before you use the pattern.
- The dots wear when the club hits the ball. Look at the dots before a session. Mark the ball again when a dot is not complete.

## If the nib is not 2 mm

1. Measure the width of the nib.
2. Open `make_ball_marking_jig.py`. Set `NIB_MM` to the measured value.
3. The nib must go into the small hole (3.5 mm at the inside surface) and touch the ball. The hole is 2.3 mm deep from the outside surface to the ball (wall 1.8 mm and standoff 0.5 mm).
4. If the nib is too wide for the small hole, a larger small dot is necessary. This changes the pattern: tell the owner of issue #102. Do not change the dot sizes in the pattern file without the owner.
5. If the nib touches the hole wall before it touches the ball, increase `HOLE_HALF_ANGLE`.
6. Run `python3 make_ball_marking_jig.py` and make sure that all the checks pass.

`NIB_MM` does not change the geometry. The script prints "DOES NOT FIT" when the nib is not narrower than a hole.

## Change the dimensions

1. Open `make_ball_marking_jig.py`.
2. Change the values in the section `PARAMETERS`.
3. Run `python3 make_ball_marking_jig.py`. The script needs `cadquery`, `trimesh`, `numpy`, `rtree`, `shapely` and `networkx`. To make the pictures again, add `--render`. The pictures need VTK (it comes with `cadquery`) and `matplotlib`.
4. The script makes the files again and does the checks on the STL files:
   1. Each STL file is watertight and is one body.
   2. Nothing of a half is below the bed. The split face is flat.
   3. No point of a half is nearer to the ball centre than the contact radius.
   4. Each of the 24 holes is open, in the correct half, with the correct diameter at the inside surface.
   5. 2000 random directions that are not in a hole hit the shell: there is no other opening.
   6. The ears of half A and half B have the same outline. The clip fits on the stacked ears: the gap at the ridges, the gap behind the ridges, the space between the two guides, the stop on the tongue, and no overlap with the halves.
   7. The distances between the features and the largest overhang.
5. If a change puts a hole too near to another feature, the script stops with a message.
