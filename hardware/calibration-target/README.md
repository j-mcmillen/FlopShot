# Camera calibration target

This folder contains the print files for the flat target of the camera calibration.
The target is a ChArUco board for OpenCV. You print it in white and black filament.
The camera calibration tool (task V3-T1, issue #75) uses it to measure the lens of each camera and the position of camera B relative to camera A.

![The face of the target as a camera sees it](calibration-target-face.png)

This target is not the calibration fixture. The calibration fixture holds golf balls and is fully black. [The calibration fixture specification](../../software/docs/calibration-fixture-spec.md) gives its design.

## Status

The owner printed the bottom variant in white and black filament on 12 December 2026. Some small black cells of the first layer did not attach well to the print bed. In a photo of the print (a phone camera, visible light), OpenCV found the 31 markers and the 48 corners. Two corners (identifiers 0 and 40) were approximately 0.7 mm to 0.8 mm from their positions, each adjacent to a defect of the print. The calibration tool must reject such corners.
No person printed the top variant at this time.
The owner measured the scale of the print of the bottom variant with a caliper on 12 December 2026: 143.4 mm across 6 squares along the long side and along the short side (model: 144.0 mm), and 119.3 mm across 5 squares. The square of this print is 23.90 mm: the print is 0.4 % small, the same in the two directions. No person measured the flatness of a print.
With the two cameras of the owner (room light, no 850 nm filters, 0.4 m to 0.8 m), OpenCV found 34 to 48 of the 48 corners in each of 40 frames. A lens calibration with these 20 pairs of frames removed approximately one corner for each view and had an RMS error of 0.23 pixel (issue #75). With the 850 nm filters and a continuous infrared lamp, OpenCV found 27 to 48 of the 48 corners in each of 40 frames (44 or more in most frames), and the lens calibration had an RMS error of 0.23 pixel (camera A) and 0.18 pixel (camera B).
The owner selected the ChArUco pattern on 11 December 2026 (task V3-T1, issue #75: "select a flat target that the user can print").
The camera calibration tool is `flopshot-calibrate` ([camera calibration](../../software/docs/calibration.md)).
The generator of synthetic images (`flopshot.synth.objects.target`) has a ChArUco board (`Charuco`, any board of `flopshot.calibration.board.BoardSpec`), a chessboard and a circle grid.
The pictures through the 850 nm filters show the pattern clearly enough for OpenCV. No person measured the contrast of the two filaments at 850 nm (task V3-T11, issue #134). Do the check "Infrared contrast" before you use the target.

## Pattern

| Parameter | Value |
| --- | --- |
| Type | ChArUco board, OpenCV pattern (not the legacy pattern) |
| Squares | 9 x 7 |
| Square | 24.0 mm |
| Marker | 18.0 mm, dictionary `DICT_4X4_50`, 31 markers |
| Corners that the tool finds | 48 |
| Smallest element | 3.0 mm (one cell of a marker) |
| White border | 7.0 mm |
| Plate | 230 mm x 182 mm x 5 mm |
| Depth of the black material | 0.6 mm from the face |

`board.json` contains these values for the software.
The camera calibration tool of pull request #201 (`flopshot-calibrate`) accepts each ChArUco board of OpenCV. Give it this file with the option `--board`. The object `board` in the file has the form that the tool reads.
The default board of that tool is different: 11 x 9 squares of 18 mm (80 corners). The tool documents tell that a board with fewer corners gives a larger uncertainty of the focal length. This board has 48 corners.

- Each marker has a number. Thus the tool can use an image that shows only a part of the target, and it cannot read the target in the incorrect direction.
- One cell of a marker is approximately 8 pixels at 0.5 m and approximately 6 pixels at 0.7 m (calculated, 4 mm lens).
- The plate goes on a print bed of 256 mm x 256 mm.
- The two cameras are 0.25 m apart and each camera is turned toward the other ([camera geometry study](../../software/docs/camera-geometry-study.md), section 13). Near the unit, one camera can see only a part of the target. The markers let the tool use these images.

## Files

| File | Contents |
| --- | --- |
| `calibration-target-white.stl` | The plate. Use white filament. |
| `calibration-target-black.stl` | The black parts of the pattern. Use black filament. |
| `calibration-target-face.png` | The face as a camera sees it |
| `calibration-target-print-view.png` | The part as the slicer shows it from above |
| `calibration-target-top-white.stl`, `calibration-target-top-black.stl`, `calibration-target-top-face.png` | The same files for the top variant (see [Two variants](#two-variants)) |
| `board.json` | The pattern values for the software |
| `make_calibration_target.py` | Python script that makes all the files and does the checks |

## Two variants

| Variant | Files | Pattern face |
| --- | --- | --- |
| Bottom | `calibration-target-white.stl`, `calibration-target-black.stl` | On the print bed. The face is flat and matte, but the small black cells of the first layer can come loose from the print bed. |
| Top | `calibration-target-top-white.stl`, `calibration-target-top-black.stl` | The last layers of the print. The cells cannot come loose. The face is less flat and less matte. Seen from above in the slicer, the pattern is correct: it is not a mirror image. |

For the top variant, set the slicer so that the top surface is not ironed and has no glossy finish. The black material is in the last 3 layers. The section "Print" below is for the bottom variant; steps 1, 2, 4, 5 and 7 apply to the two variants.

A target on paper is also possible: print the picture of the face with a laser printer at 100 % and bond the paper to a flat, rigid plate. Black toner is usually dark at 850 nm. Many inkjet inks are not.

## Print

The pattern face is the bottom of the part. It is on the print bed.
Seen from above in the slicer, the pattern is a mirror image. This is correct. Do not mirror the part.

1. Open the two STL files together in the slicer. When the slicer asks, load them as one object with more than one part. Do not move one part relative to the other.
2. Give the white filament to the plate and the black filament to the pattern.
3. Use a print bed with a matte texture (textured PEI). A smooth bed gives a glossy face, and a glossy face reflects the strobe.
4. Use PLA with a matte surface. Do not use "silk" or glossy filament.
5. Use a layer height of 0.2 mm. The black material is then in the first 3 layers only.
6. Use 8 bottom layers or more. White filament lets some infrared light through. With few bottom layers, the infill can show in the image.
7. Let the part become cool on the print bed before you remove it. This helps to keep it flat.

## Checks after the print

| Check | Procedure | Satisfactory result |
| --- | --- | --- |
| Scale | Measure the distance across 8 squares along the long side, and across 6 squares along the short side, with a caliper. | 192.0 mm and 144.0 mm. If the values are different, divide by 8 and by 6 and give the measured size of a square to the calibration tool. |
| Flat | Put a straight edge on the face along the two diagonals. | The gap is less than approximately 0.3 mm (first value). |
| Infrared contrast | Look at the target with one camera through the 850 nm filter, with the light that the calibration uses. | The white squares are bright and the black squares are dark. |

Some black filaments are bright at 850 nm. If the black squares are not dark in the image, use a different black filament. A filament with carbon black is usually dark.

A scale error of the target goes into the distance between the cameras, and then into the ball speed. The calibration fixture finds this error later (scale check).

## Use

**WARNING: THE STROBE GIVES INFRARED RADIATION THAT YOU CANNOT SEE. THE FILTERS STOP THE ROOM LIGHT, THUS THE CALIBRATION NEEDS 850 NM LIGHT. READ [THE SAFETY DOCUMENT](../../docs/safety.md) BEFORE YOU HOLD THE TARGET IN FRONT OF THE UNIT.**

- Use the page "Camera calibration" of the capture app ([camera calibration](../../software/docs/calibration.md), section 5.5). The strobe gives the light. Select `board.json` of this folder and give the measured sizes of the square and of the marker.
- Do the camera calibration with the filters installed and the focus locked.
- Show the target to the two cameras in many positions: near and far, in the centre and in each corner of the image, and tilted in different directions.
- Hold the target at its edge. Your hand can cover a part of the pattern.
- Do not bend the target.

## Change the dimensions

1. Open `make_calibration_target.py`.
2. Change the values in the section `PARAMETERS`.
3. Run `python3 make_calibration_target.py`. The script needs `opencv`, `shapely`, `trimesh` and `manifold3d`.
4. The script makes the files again and does the checks. One check finds the pattern in the picture of the model with OpenCV. The script does all the checks. If a check fails, the exit status is 1, but the files are written.
