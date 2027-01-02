# Enclosure, version 2

This version is for the board of revision N, two Innomaker U20CAM-9281M cameras and a K-LC2 radar module on its own small board. The positions come from [the study of the geometry of the unit](../../software/docs/unit-geometry-study.md) (issue #621).

Status: 31 December 2026. Designed and checked by the script. **Not printed, not assembled, not tested.** [Version 1](README.md) is the enclosure that is in use.

![Version 2, seen from the front right](enclosure-v2-front-iso.png)

**WARNING: THE STROBE GIVES INFRARED RADIATION THAT YOU CANNOT SEE. VERSION 2 HAS NO EYE GUARD (DECISION OF THE OWNER). IT DOES NOT KEEP THE EYES OF PERSONS AND ANIMALS 100 MM FROM THE EMITTERS. THE EMITTERS ARE 146 MM ABOVE THE FLOOR, LEVEL WITH THE EYES OF A CRAWLING CHILD OR A PET. IF A FAILURE KEEPS THE EMITTERS ON, THE RADIATION CAN BE DANGEROUS TO THE EYES AT LESS THAN 77 MM. DO NOT LOOK INTO THE EMITTERS FROM THE FRONT. READ [THE SAFETY DOCUMENT](../../docs/safety.md). DO NOT USE THE UNIT WHERE CHILDREN OR ANIMALS CAN COME NEAR IT. DISCONNECT THE POWER WHEN YOU DO NOT USE IT.**

## Parts to print

One of each. The STL files are already turned for the print bed. The files have the start `enclosure-v2-`.

| File | Part |
| --- | --- |
| `camera-a-mount.stl`, `camera-b-mount.stl` | Camera mounts, with the letter A or B on the front |
| `board-plate.stl` | Plate for the main board, with arrows to the side of A and of B |
| `radar-mount.stl`, `radar-retainer.stl` | Mount for the radar board, and the frame that holds the module |
| `foot-left.stl`, `foot-right.stl` | Feet |
| `end-stop-a.stl`, `end-stop-b.stl` | Covers for the rail ends. They set the position of the camera mounts |
| `gauge-short.stl` (26 mm), `gauge-long.stl` (86 mm) | Tools for the assembly. They are not parts of the unit |
| `test-*.stl` | Optional small parts to test the holes before the long prints |

`enclosure-v2-*.step` are the same parts for a CAD program, and `enclosure-v2-assembly.step` is the full unit.

Print settings (proposed, not tested): PLA, layers of 0.2 mm, 4 walls, 40 % infill (20 % for the feet and the gauges), no supports. Examine the small overhang of the radar retainer in the preview. The quantity is 570 g or less.

## Hardware

| Part | Quantity | Where |
| --- | --- | --- |
| Aluminium rail 2020, 400 mm, slot 6 mm (European standard) | 2 | Frame |
| T-nut M3 for this rail, slide-in | 28 | 14 for each rail |
| Screw M3 x 12, button head or socket head | 28, and 4 | Rails, and the radar retainer |
| Washers for each rail screw: flat, spring, flat | 28 sets | The screw then goes approximately 5.2 mm behind the plate and does not touch the bottom of the slot |
| Screw M3 x 8 | 4 | Main board. A nylon screw is better at H1, near the antenna |
| Screw M2 x 8 | 8 | Cameras |
| Heat-set insert M3, outside diameter 4.2 mm, length 5 mm or 6 mm | 8 | 4 for the board, 4 for the radar |
| Heat-set insert M2, outside diameter 3.0 mm, length 3 mm | 8 | Cameras |
| Perfboard 50 mm x 70 mm x 1.6 mm, and the parts of [the radar board](../docs/external-radar-wiring.md) | 1 | Radar |

Do not use countersunk screws. Their heads push the holes of the camera and of the board apart. Version 1 uses larger inserts: the holes are different.

## Assemble

![The two gauges (green) and the end stops (orange)](enclosure-v2-gauges.png)

"Left" and "right" are as seen from the front (from the ball). Camera A is on the right, camera B on the left.

1. **Inserts.** Install one M2 insert and one M3 insert first. If they are loose or do not go in, change `M2_HOLE` or `M3_HOLE` in the script. Then install all of them, straight and level with the face. The boss next to the USB plug of each camera has a thin wall of approximately 1 mm: push slowly.
2. **T-nuts.** Put them into the rails from the end. Front slot of each rail: 8. Rear slot of each rail: 6 (end stop, foot, foot, end stop). For a later change to left-handed, add 2 in the front slot between camera B and the board.
3. **End stops and feet.** Install the two end stops from the rear. They touch the ends of the two rails. Install the feet from the rear at 130 mm from the middle. Do not tighten the screws. Put the two gauges between the rails: they hold the rails 20 mm apart. Then tighten the screws and make sure that the gauges still move.
4. **Camera mount A.** Push it against its end stop. Tighten its four screws.
5. **Radar mount.** Push it against camera mount A. Tighten it. Do this before you install the radar board, which covers two of the screws.
6. **Board plate.** Put the gauge 26 between the radar mount and the plate. Push the plate against it and tighten it.
7. **Camera mount B.** Push it against its end stop and tighten it. The gauge "CAMERA 86" must go into the space with approximately 0.5 mm of play. If it does not, measure the length of the rails.
8. **Gauges.** Pull them out to the front.
9. **Main board.** Disconnect its power. Turn it upside down: the emitters at the top, J1 and the USB end of the controller board on the left. Install it on the four posts. J4 (CAM A) is then on the side of the arrow A.
10. **Radar board.** Build it as [the build sheet](../docs/external-radar-wiring.md) tells. The pin row is horizontal and above the module, with pin 1 on the left. The sheet also tells how to mark and drill the four holes. Install the module only after the checks of the build sheet.
11. **Cameras.** Connect the USB cable to the camera first: you cannot reach the plug easily later. Put the cable through the window. Install the camera with four M2 screws. The holes STROBE and FSIN are at the top.
12. **Cables.** Put the USB cable of each camera down behind the upper rail, and attach it with a cable tie through the two slots of the mount. Connect camera A to J4 and camera B to J5. Attach the radar cable at the radar mount.
13. **Calibration.** Do [the test plan](../../docs/unit-v2-test-plan.md). **Set "Camera spacing (mm)" to 350 on the page "Camera calibration" of the app.** With the default of 250 mm, the app refuses this unit. Also enter the height of the cameras above the mat (120 mm with a mat of 26 mm).

Do the calibration again each time you loosen a camera, a camera mount or a rail screw.

## Left-handed

Move the radar mount to the side of camera B, against camera mount B, and use the gauge 26 between it and the board plate. The straight USB plug at J1 then does not fit: its cable goes through the space of the perfboard. Use a plug with a right angle.

## Change the dimensions

The script is `make_enclosure_v2.py`. It needs `cadquery`, `trimesh` and `shapely`, and `vtk` for the pictures. It reads the board through `make_enclosure.py`.

Run `python make_enclosure_v2.py --render`. The script writes only files with the start `enclosure-v2-`. It does not make the pictures `enclosure-v2-gauges.png` and `enclosure-v2-marks.png`. It does these checks (all pass):

| Check | Result |
| --- | --- |
| Each part is one solid, watertight, and fits the bed of the P1S | Pass |
| No part touches another part, the board, its component envelope, a plug or a screw head | Pass |
| The gauges and the end stops fit | Pass |
| Free space around the USB plug of each camera | 1.0 mm |
| Optical centres 350 mm apart, 146 mm above the floor | Pass |
| View of each camera, 27.5° x 17.5° about its axis | Free. The nearest part is 36.8° from the edge |
| Beam of the radar, 80° x 34° | Free. The nearest part is 39.8° from the edge |
| Light from each of the 12 emitters to the ball, the club and the fixture | Free |

Not measured: the positions of the real holes, the fits, the temperature, and the plug of the USB cable (the model has a size from photographs of the camera).
