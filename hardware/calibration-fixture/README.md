# Calibration fixture

This folder contains the print files for the calibration fixture of FlopShot (task V3-T3, issue #77).
The calibration fixture is one printed part that holds four golf balls, `B1` to `B4`, at known positions.
The user puts it on the mat at the tee position and points its sight line at the target.
The fixture solver uses the images of the four balls. It finds the aim, the level and the distance, and it examines the camera calibration.
[The calibration fixture specification](../../software/docs/calibration-fixture-spec.md) gives the design. This folder contains the model of that design. The section numbers in this document are the sections of the specification.

![The fixture with the four balls, seen from the side of the unit](calibration-fixture-iso.png)

## Status

The part is printed. The bench trials of 28 December 2026 used it with four golf balls and the real cameras (issues #527, #530 and #535). No person measured the printed part.
The model follows revision 3 of the specification (11 December 2026). The script `make_calibration_fixture.py` does 11 groups of checks.
The specification has five items that are in conflict or not complete. See [Conflicts with the specification](#conflicts-with-the-specification).
Two of these items give lines with the word KNOWN in the checks. Item 1 gives four lines (one for each ball). Item 2 gives one line.
A KNOWN line shows the measured value and the section. It does not make the exit status non-zero. The script exits with status 0 when all the other checks pass.
The vial of the spirit level is not chosen. The pocket has first values (see [Spirit level pocket](#spirit-level-pocket)).

**WARNING: THE STROBE GIVES INFRARED RADIATION THAT YOU CANNOT SEE. THE STROBE FLASHES DURING THE SESSION CALIBRATION. READ [THE SAFETY DOCUMENT](../../docs/safety.md) AND [SECTION 16 OF THE SPECIFICATION](../../software/docs/calibration-fixture-spec.md#16-safety) BEFORE YOU USE THE CALIBRATION FLASHES.**

## Files

| File | Contents |
| --- | --- |
| `calibration-fixture.stl` | The part, for the slicer. Print orientation: bottom face on Z = 0, fixture X axis along the printer X axis. Coordinates are the fixture frame (origin below the centre of `B1`). Move the part to the centre of the bed in the slicer. |
| `calibration-fixture.step` | The same part for a CAD program |
| `calibration-fixture-assembly.step` | The part and four models of golf balls (diameter 42.67 mm) at the design positions |
| `calibration-fixture-iso.png`, `calibration-fixture-top.png`, `calibration-fixture-unit-view.png`, `calibration-fixture-sight-view.png` | Renders: from the unit side and above, from above, from the unit (the view of the cameras), along the sight line |
| `fixture-definition-design.json` | Fixture definition (section 13) with the design positions only. `measured_positions_m` and `measurement` are `null`. The app can use it before the part is measured (it then gives the warning `fixture_not_measured`). |
| `make_fixture_definition.py` | Tool that makes the fixture definition from the measured values (section 12.2) |
| `measurement-input-example.json` | Example input for the tool: the values of the example of section 13.3 |
| `make_calibration_fixture.py` | Python script that makes the part files and the renders, and does the checks |

## Geometry

Coordinates are the fixture frame of section 4, in millimetres: +X along the sight line to the target, +Y away from the unit, +Z up. Z = 0 is the bottom face. The origin is directly below the centre of `B1`.

| Feature | Value | Name in the script |
| --- | --- | --- |
| Base | X from -40 to 170, Y from -30 to 110, 8 thick, corner radius 5 (section 11.1) | `BASE_X`, `BASE_Y`, `BASE_T`, `BASE_CORNER_R` |
| Ball centres | `B1` (0, 0, 32), `B2` (130, 0, 32), `B3` (35, 80, 90), `B4` (95, 80, 115) (section 5.1) | `BALL_CENTRES` |
| Pedestals of `B1` and `B2` | Diameter 22, top face at Z = 12.80 | `SEAT_OUTER_D`, `SEAT_TOP_Z` |
| Posts of `B3` and `B4` | Diameter 22, top face at Z = 70.80 and 95.80, fillet radius 4 at the base | `SEAT_TOP_Z`, `POST_FILLET_R` |
| Seat | Hole of 18.0 diameter, 4.0 deep, chamfer 0.3 x 45 degrees. The ball touches the outer edge of the chamfer (contact circle radius 9.3) (section 8.1). | `SEAT_HOLE_D`, `SEAT_HOLE_DEPTH`, `SEAT_CHAMFER` |
| Rear sight | Plate X from -37.5 to -34.5, Y from -5 to 5, to Z = 66. Notch 2.0 wide and 4.0 deep, bottom at Z = 62.0 (section 9.1). | `REAR_SIGHT_X`, `NOTCH_W`, `NOTCH_DEPTH` |
| Front sight | Plate X from 164.5 to 167.5, Y from -5 to 5, to Z = 56. Blade 1.6 wide, top at Z = 62.0 (section 9.1). | `FRONT_SIGHT_X`, `BLADE_W`, `SIGHT_LINE_Z` |
| Sight line | Z = 62.0, in the plane Y = 0, 202 mm from the rear plate to the front plate | `SIGHT_LENGTH` |
| V-notches | At X = 0 in the near edge and in the far edge. 90 degrees, 2.0 deep, through the full thickness (section 4). The line between them goes through the reference point. | `VNOTCH_*` |
| Spirit level pocket | Centre X = 65, Y = -18, diameter 15.5, 6.0 deep (section 10) | `SPIRIT_LEVEL_*` |
| Engraved marks | 0.6 deep in the top face of the base (section 11.1). `B1` to `B4`. An arrow and the word `TARGET` along +X. The words `UNIT SIDE` along the near edge. A frame with the words `FIXTURE ID`. | `MARK_DEPTH`, `BALL_LABELS`, `ARROW_*`, `ID_FRAME_*` |
| Size of the part | 210 x 140 x 95.8. With the balls: height 136.3. | - |

- The marks read from above, with the bottom of the letters toward the unit (-Y). They are outside the outline of the balls seen from above. Thus you can read them with the balls installed.
- No mark cuts a pedestal, a post, a sight, a V-notch or the pocket. The nearest is 3.6 mm or more from these features (check 9).
- The material between two adjacent letters of a word is 0.8 mm or more (check 9). Thus the printer can make the wall between the letters. To get this gap, the script adds the same extra space after each letter of a word. The extra space is 0.20 mm in `TARGET`, 0.25 mm in `UNIT SIDE` and 0.75 mm in `FIXTURE ID`. `B1` to `B4` need no extra space. The centre of each word does not move.
- The only round edges of 20 mm to 80 mm diameter are on the axes of the seats. These are the pedestals and the posts (22 mm), and the tangent edge of the fillet at the base of each post (30 mm). See [Conflicts with the specification](#conflicts-with-the-specification), item 4.

![The fixture seen from above](calibration-fixture-top.png)

![The fixture seen from the unit (the view of the cameras)](calibration-fixture-unit-view.png)

## Material

Section 7 gives the rules.

- The body must be dark at 850 nm. Thus the balls are the only bright objects of the fixture.
- Use matte black PLA or PETG with carbon-black pigment (first value). Carbon black absorbs near-infrared light.
- Do not use white, grey or coloured filament, transparent filament, "silk" or glossy filament, or filament that shines in the dark.
- Some black plastics let near-infrared light through or reflect it. The datasheet usually does not give the reflection at 850 nm.
- **Item to examine (task V3-T11, issue #134):** record a printed sample of the filament next to a golf ball with the 850 nm lamp, through the filter. In a calibration frame, each part of the body must be 20 grey values or less above the background. If the body is too bright, use a different filament or paint the body with a matte black paint that is dark at 850 nm. Then examine it again.
- The marks are engraved. Do not fill them with paint or ink of a different colour.
- For the `fixture_id`, see step 16 of the [measurement procedure](#measurement-procedure).

## Print

Section 11.3 gives the settings (first values).

| Item | Value |
| --- | --- |
| Number of pieces | One |
| Size of the print | 210 mm x 140 mm x 95.8 mm |
| Printer bed | 220 mm x 220 mm or larger. On a bed of 220 x 220 there is 5 mm on each side in X. Use no brim, or a brim of 4 mm or less. On a bed of 256 x 256 there is 23 mm on each side in X. |
| Orientation | Bottom face on the bed. Fixture X axis (the long side) parallel to a printer axis. Then a skew of the printer axes does not move the sights and the seats of `B1` and `B2` from one line (section 11.2). |
| Material | See [Material](#material) |
| Layer height | 0.2 mm or less |
| Walls | 4 or more |
| Infill | 30 % or more |
| Supports | Not necessary |

After the print, examine the part:

1. The bottom face must be flat: 0.3 mm or less over the full base (section 11.2). Put the part on the surface plate. It must not rock.
2. Remove all strings and burrs from the notch of the rear sight, the blade of the front sight and the seats. Do not cut the chamfer of a seat.
3. Measure the width of the notch (2.0 mm) and of the blade (1.6 mm). Tolerance ±0.1 mm.

## Parts to buy

| Item | Quantity | Note |
| --- | --- | --- |
| New white golf ball, all of one model | 4 | Do not use balls with a colour, a matte coloured paint or large printed patterns. Do not use the marked balls for the spin (section 7.3). |
| Circular spirit level (bull's-eye level) | 1 | First value: 15 mm diameter, 8 mm high. Get the sensitivity from its datasheet. A different size needs a different pocket (see [Spirit level pocket](#spirit-level-pocket)). |
| Two-part epoxy adhesive | 1 | Section 8.3 (first value) |
| Height gauge, flat surface plate, digital caliper of 200 mm | 1 each | For the measurement (section 12.1) |

## Assembly

1. Measure the diameter of each ball before you bond it (steps 1 to 3 of the [measurement procedure](#measurement-procedure)). Keep each ball in a cup with its name (`B1` to `B4`) until you bond it. Do not write on the ball.
2. Clean each seat. Put each ball in its seat without adhesive. The ball must touch the edge of the chamfer on the full circle and must not rock.
3. Bond the spirit level in its pocket:
   1. Put the fixture on a flat surface. Make the surface horizontal: a reference level on the surface must show it.
   2. Put a small quantity of adhesive in the pocket. Put the spirit level in the pocket.
   3. Move the spirit level until the bubble is in the centre. Keep the bubble in the centre while the adhesive cures.
   4. Examine the result: turn the fixture 180 degrees on the same place of the surface. The bubble must stay in the centre, within one half of a division.
   5. If the bubble moves, the vial is not parallel to the bottom face. Bond the spirit level again. If you cannot, do not confirm the level in the app.
4. Apply a small quantity of two-part epoxy adhesive on the chamfer of one seat (section 8.3).
5. Turn the logo and the number of the ball to +Y and up: away from the unit (section 7.3). A dark mark can cut the image of a ball.
6. Put the ball in its seat. Push it down while the adhesive cures.
7. The adhesive must not come above the top face of the seat. Remove adhesive that comes out before it cures. Thus the outline of the ball stays clean.
8. Do steps 4 to 7 for the other three balls.
9. Let the adhesive cure fully. The datasheet of the adhesive gives the time.
10. Do not move the balls after the measurement. If you remove or replace a ball, measure the fixture again and give it a new `fixture_id` (section 8.3).

## Measurement procedure

The checks of the app are only as accurate as the known positions of the balls. Thus measure each fixture after the assembly.
Section 12 gives the method and the error budget.

Tools (owner decision): a height gauge, a flat surface plate and a digital caliper of 200 mm. The surface plate can be a granite plate or a thick glass plate.

**Accuracy.** The positions of the far balls (`B3` and `B4`) must be correct to 0.1 mm or better (1 sigma, section 12.3). An error of 0.1 mm in X of the far row gives approximately 0.08 degrees of aim error. An error of 0.1 mm in Z gives approximately 0.07 degrees of level error. The app cannot find these errors. Thus each span must be correct to approximately 0.05 mm, and each height to 0.05 mm or better.

Before you bond the balls:

1. Measure the diameter of each ball with the caliper in three different directions.
2. Calculate the mean for each ball. Record it in metres (`D1` to `D4`; for example 42.68 mm is 0.04268).
3. If the three values of a ball are more than 0.1 mm apart, measure that ball again.

After the adhesive is fully cured:

4. Put the fixture on the surface plate. Clean the surface plate and the bottom face of the fixture first.
5. Measure at a temperature within 5 K of the temperature of the room where you use the fixture. Wait until the fixture has the temperature of the room. Record the temperature.
6. Set the height gauge to zero on the surface plate.
7. Measure the height of the top of each ball above the surface plate. Move the gauge slowly over the top of the ball and record the largest value. Do each measurement three times. If the three values are more than 0.05 mm apart, measure again. Record the mean in metres (four values).
8. Measure the outside span of each pair of balls with the caliper (six pairs: `B1-B2`, `B1-B3`, `B1-B4`, `B2-B3`, `B2-B4`, `B3-B4`). Put the outside jaws on the outer sides of the two balls. Turn the caliper slowly. Record the largest value. The largest value is the distance between the centres plus the half diameters of the two balls.
9. Do each span three times. If the three values are more than 0.05 mm apart, measure again. Record the mean in metres.
10. The span `B1-B4` is approximately 192 mm. This is near the limit of a caliper of 200 mm. If the caliper cannot reach one pair, record five pairs. The calculation then has no redundancy: it cannot find an error of one value. The tool gives a warning.
11. Write the values in a JSON input file. Use `measurement-input-example.json` as the template:
    - `fixture_id`: a new name for this fixture and this measurement, 1 to 64 characters: letters, digits, `.`, `_`, `-`. For example `fixture-01-2026-12-20`.
    - `date`, `temperature_degc`, `ball_diameter_m`, `ball_top_height_m`, `pair_span_m` (five or six pairs).
    - `aim_offset_deg`: `0.0`. No method to measure it exists at this time (section 20). The tool refuses a value of more than 5 degrees (positive or negative). It gives a warning for a value of more than 2 degrees.
    - `notes`: free text.
12. Run the tool:

    ```
    python3 make_fixture_definition.py my-measurement.json -o fixture-01-2026-12-20.json
    ```

    The tool does not replace an output file that exists. To replace it, add `--force`. The tool never writes the output over the input file, also with `--force`.

13. The tool does steps 1 to 7 of section 12.2. It fits the positions to the distances, calculates the RMS of the distance residuals and turns the positions by `aim_offset_deg` one time. It prints the RMS and the residual of each pair.
14. Examine the RMS:
    - A measurement with the usual errors of the tools gives an RMS below approximately 0.06 mm.
    - If the RMS is more than 0.06 mm, the tool gives a warning. It writes the file. One value is probably wrong. Measure again.
    - If the RMS is more than 0.15 mm, the tool does not write the file and stops with exit status 1. Examine the values and measure again.
    - The limit of 0.15 mm of the specification does not find all wrong values. It does not find one wrong span of less than approximately 0.7 mm to 1.8 mm. Thus do not ignore the warning.
15. If the tool refuses the input or the command (exit status 2), the message tells which value is not correct. A usual cause is millimetres in place of metres.
16. Write the `fixture_id` on the fixture. The safe method is a label or a marker on the bottom face. The cameras do not see the bottom face.
    Do not write it with a marker in the frame on the top face, or on another face that the cameras see. A marker can be bright at 850 nm.
    Use the frame only if you examined the marker with the 850 nm lamp through the filter (task V3-T11, issue #134) and it is dark.
17. Give the fixture definition file to the app: on the page "Session calibration" (menu "Tools"), push "Select fixture file...". The app checks the file and copies it into its calibration store as `fixture.json` (section 13.1).

Measure the fixture again, and give it a new `fixture_id`, after one of these events (section 12.1):

- The fixture fell or got a knock.
- A ball was removed or replaced.
- Two session calibrations in sequence give the reason `scale_corrected` (section 14.3).

Do not change a fixture definition file that a session calibration used. Make a new file with a new `fixture_id`.

To examine the tool, run `python3 make_fixture_definition.py --self-test`. It examines the example of section 13.3, five pairs, an RMS that is too large, a non-zero `aim_offset_deg` and incorrect inputs. It also examines the warnings and the protection of the output file.

## Use

[Section 17 of the specification](../../software/docs/calibration-fixture-spec.md#17-sequence-for-the-user) gives the full sequence. In short:

1. Remove the tee. Put the fixture on a flat part of the mat with `B1` at the tee position and the far row away from the unit. The V-notches show the reference point.
2. Look at the spirit level. Make the mat level if it is necessary.
3. Point the fixture with the sight line: from behind the fixture, look through the notch of the rear sight. Turn the fixture about `B1` until the blade is in the centre of the notch and the target is immediately above the blade (section 9.1). Release it with care.
4. Go to the computer. On the page "Session calibration" of the app (menu "Tools", "Session calibration..."), tell the app if you made the mat level with the spirit level ("Level reference"). Then push "Start the calibration: this arms the strobe". You do not push R. The cameras must be in the stream mode (the default), and the controller must have firmware 0.8.0 or later.
5. Move, point or remove the fixture only when the strobe is not armed.

Put your eye a few millimetres above the sight line (Z = 62 mm). If your eye is at Z = 62 mm exactly, the top of the blade is on the bottom of the notch. Then you cannot see the blade. The render below has the eye 350 mm behind the rear sight and 5.5 mm above the sight line.

![The view along the sight line: the blade in the notch](calibration-fixture-sight-view.png)

## Safety

**WARNING: THE STROBE GIVES INFRARED RADIATION THAT YOU CANNOT SEE. DO NOT LOOK AT THE EMITTERS WHEN THE BOARD HAS POWER. THE RADIATION CAN CAUSE INJURY TO YOUR EYES.**

- Point the fixture before you arm the strobe. Point it from behind (the -X side), not from the side of the unit.
- After you arm the strobe, do not touch the fixture. Do not stand in front of the unit.
- Keep children and animals away from the unit during the session calibration.
- Read [section 16 of the specification](../../software/docs/calibration-fixture-spec.md#16-safety) and [the safety document](../../docs/safety.md). Section 2.5 of the safety document gives the exposure values and the distances of the calibration flashes. Keep 100 mm or more between the emitters and the eyes. The values are a calculation, not a measurement.

## Spirit level pocket

The vial is not chosen. The pocket has first values for a vial of 15 mm diameter and 8 mm height:

| Item | Value | Name in the script |
| --- | --- | --- |
| Vial diameter | 15.0 mm | `SPIRIT_LEVEL_VIAL_D` |
| Vial height | 8.0 mm (only for the check of the top of the vial) | `SPIRIT_LEVEL_VIAL_H` |
| Pocket diameter | Vial diameter + 0.5 mm = 15.5 mm | `SPIRIT_LEVEL_POCKET_D` |
| Pocket depth | 6.0 mm from the top face of the base. 2.0 mm of floor stays. | `SPIRIT_LEVEL_POCKET_DEPTH` |
| Top of the vial | Z = 10.0 mm (limit Z = 14 mm, section 10) | - |

The printed diameter of a hole can be different from the model. Before you bond the vial, test its fit in the printed pocket. The vial must go in without force and must not rock.

When you know the vial:

1. Set `SPIRIT_LEVEL_VIAL_D` and `SPIRIT_LEVEL_VIAL_H` to the dimensions of the vial.
2. Set `SPIRIT_LEVEL_POCKET_DEPTH` so that the top of the vial is at Z = 14 mm or lower and the floor is 2 mm or more. The base is 8 mm thick: the pocket can be 6 mm deep or less.
3. The pocket diameter must be 16 mm or less (section 7.2, section 10). Thus the vial must be 15.5 mm or less in diameter.
4. Run the script. Check 8 examines these limits.

## Change the dimensions

1. Open `make_calibration_fixture.py`.
2. Change the values in the section `PARAMETERS`. The comment of each value gives the section of the specification.
3. Run `python3 make_calibration_fixture.py --render`. The script needs `cadquery`, `trimesh` and `numpy`. It takes approximately one minute.
4. The script makes all the files again and does the checks. It prints PASS, KNOWN or FAIL for each check. If a check fails, the exit status is 1.
   A KNOWN line is a known conflict of the specification (items 1 and 2 of [Conflicts with the specification](#conflicts-with-the-specification)). It does not change the exit status. If the measured value of a KNOWN item is not the expected conflict value, the line is a FAIL.
   The last line gives the number of KNOWN items (five at this time).
5. If you change the ball positions, change `DESIGN_POSITIONS_M` in `make_fixture_definition.py` too. The model script stops if the two are different.

## Conflicts with the specification

The model keeps each dimension of the specification. These items are in conflict or not complete. The owner must decide them.

1. **Space under the ball (section 8.1).** The specification asks for 2 mm or more of space under the ball inside the hole. It also gives a hole 4.0 mm deep. The ball has R = 21.335 mm and the contact circle has rc = 9.3 mm. Thus the ball goes R − √(R² − rc²) = 2.134 mm below the top face. Thus the space is 4.0 − 2.134 = 1.866 mm. Check 4 shows KNOWN for each ball (four lines). A hole of 4.2 mm depth gives 2.07 mm. A larger ball goes less deep (2.126 mm for 42.80 mm). Thus 4.2 mm is enough for all balls.
2. **Straight length of the near edge (section 9.2).** Section 9.2 gives a straight edge of 210 mm. Section 11.1 gives a corner radius of 5 mm. Thus the straight part is 200 mm (X from -35 to 165). Also the V-notch of section 4 cuts the near edge at X = 0 (4 mm wide). A stick touches the edge on the two sides of the notch. Check 7 shows KNOWN for the 210 mm (one line).
3. **Ball centre height (section 8.1).** √(R² − rc²) = 19.2014 mm, not 19.20 mm. The model centres are 0.0014 mm above the positions of section 5.1. This is less than the check limit of 0.01 mm.
4. **Round edge of 30 mm (section 7.2).** The fillet of radius 4 at the base of each post (section 11.1) makes a tangent edge of 30 mm diameter on the base. The edge is on the axis of the post. Section 7.2 permits round features of 20 mm to 80 mm only at the seats. The edge is smooth and is below the post. Task V3-T11 can examine it in the images.
5. **Eye height for the sight line (section 9.1, step 2).** At the height of the sight line (Z = 62 mm), the top of the blade is exactly on the bottom of the notch. The user cannot see the blade. The eye must be a few millimetres higher. This README tells the user this.

## Later

- A method to measure `aim_offset_deg` (section 20). The tool can use the value, but no measurement procedure exists.
- An examination that a caliper of 200 mm can reach each pair of balls (section 20). The span `B1-B4` is approximately 192 mm. The jaws must reach the outer sides of `B1` and `B4`, which are 83 mm apart in height.
- The vial of the spirit level, and the reflection of the vial at 850 nm (section 10, task V3-T11).
- The version in two pieces for a bed smaller than 215 mm x 145 mm (section 11.3). Not made.
- The gaps of the sights and the posts for the decided camera arrangement (section 6.4, section 20).
