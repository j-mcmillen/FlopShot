# Filter cap

This folder contains the print files for the filter cap.
The filter cap is a 3D-printed part. It goes on the front of the camera lens and holds the 850 nm band-pass filter in front of the lens.
The system uses two cameras. Print two caps.

![Cross-section of the filter cap](filter-cap-section.png)

## Status

No person printed the cap at this time.
The owner measured the outside diameter of the lens front (14.0 mm) and the diameter of the filter disc (12.4 mm) on 11 December 2026. The thickness of the disc and the other values come from the pages of the sellers.
Print one cap and do the checks in this document before you print the second cap.

## Parts that the cap is made for

| Part | Value | Source |
| --- | --- | --- |
| Lens | M12 mount, focal length 4 mm, F2.0, image circle 1/2.5 inch | Seller |
| Lens front | Outside diameter 14.0 mm | Measured by the owner |
| Filter | Round disc, diameter 12.4 mm, 850 nm band-pass | Diameter measured by the owner |
| Filter thickness | 1.0 mm | Seller, not measured |
| Filter pass band | Approximately 815 nm to 880 nm at half of the maximum | Read from the graph of the seller, not measured |
| Camera | Innomaker U20CAM-9281M, OV9281 sensor (1/4 inch) | [System overview](../../docs/system-overview.md) |

## Files

| File | Contents |
| --- | --- |
| `filter-cap-bore-14.2.stl` | The cap. Print this file first. |
| `filter-cap-bore-14.1.stl` | The same cap with a smaller bore. Use it if the first cap is loose. |
| `filter-cap-bore-14.3.stl` | The same cap with a larger bore. Use it if the first cap does not go on the lens. |
| `filter-retainer-ring.stl` | A thin ring that holds the disc in the cap. It is not always necessary (see "Assemble"). |
| `filter-cap-section.png` | Cross-section of the cap with the dimensions |
| `make_filter_cap.py` | Python script that makes all the files above |

## Dimensions

| Dimension | Value |
| --- | --- |
| Outside diameter | 17.4 mm (bore 14.2 mm) |
| Height | 7.25 mm |
| Bore for the lens | 14.1 mm, 14.2 mm or 14.3 mm |
| Length of lens in the bore | 5.0 mm (5.6 mm without the ring) |
| Pocket for the disc | Diameter 12.6 mm, depth 1.05 mm |
| Clear opening at the front of the disc | 11.4 mm |
| Front lip | Thickness 0.6 mm. The opening becomes larger to the front at 45 degrees. |
| Retainer ring | 11.4 mm x 13.8 mm, thickness 0.6 mm |

The pocket is 0.05 mm deeper than the disc. Thus the cap does not clamp the glass.
The front lip holds 0.5 mm of the edge of the disc. The shoulder between the pocket and the bore is 0.8 mm wide.
Measure the thickness of the disc. If it is not 1.0 mm, change `FILTER_T` in the script.

## Print

1. Use a matte black material. PETG and PLA are satisfactory.
2. Put the front face of the cap on the print bed. The bore points up. Supports are not necessary.
3. Use a layer height of 0.2 mm.
4. Use 4 perimeters or 100 % infill. The part is small.
5. Print the ring flat on the bed.

Some black materials let infrared light through thin walls.
After you print the cap, do the check for infrared light in "Checks".

## Assemble

**CAUTION: DO NOT USE CYANOACRYLATE ADHESIVE NEAR THE FILTER OR THE LENS. ITS VAPOUR MAKES A WHITE LAYER ON GLASS.**

1. Hold the disc by its edge. Do not touch the faces.
2. Put the cap on a clean surface with the bore up.
3. Put the disc into the pocket.
4. Look at the front rim of the lens.
   - If the opening of the rim is smaller than 12.4 mm, the rim holds the disc. The ring is not necessary.
   - If the opening of the rim is 12.4 mm or larger, put the ring into the bore, on the disc.
5. Push the cap on the lens until it stops.
6. Make sure that the cap does not move when you touch it lightly. If it moves, use the cap with the smaller bore.
7. Adjust the focus of the lens with the cap installed and with the light of the strobe. Then tighten the lock ring of the lens.

The cap turns with the lens when you adjust the focus. This is correct.

To clean the disc, use lens tissue and isopropyl alcohol.

## Checks

Do these checks with the first cap.

| Check | Procedure | Satisfactory result |
| --- | --- | --- |
| Fit | Push the cap on the lens. | The cap goes on by hand and stays in position. |
| Shade from the cap | Remove the disc and the ring. Point the camera at a wall with equal light. Compare the image with the cap and without the cap. | The corners of the image are not darker with the cap. |
| Infrared light through the cap | Install the disc. Put aluminium foil on the front opening. Point the strobe or a bright lamp at the cap. | The image is dark. |
| Filter | Install the disc. Look at room light from LED lamps, then at the strobe. | Room light is dark. The strobe is bright. |

If the cap makes the corners darker, the opening is too small for this lens.
Then a filter disc with a larger diameter is necessary. Change `FILTER_D` and `OPENING_D` in the script.

## Estimates that no person measured

- **Field of view.** The seller gives 114 degrees (diagonal) for a 1/2.5 inch sensor. The OV9281 sensor is smaller. The first estimate for this camera was 60 degrees (horizontal) and 70 degrees (diagonal). The camera calibrations gave a focal length of 1372 pixels: approximately 50 degrees (horizontal) and 58 degrees (diagonal).
- **Clearance.** The estimate of the light cone at the front face of the disc is 9.5 mm with the ring installed. The opening is 11.4 mm. This estimate uses an assumed position of the lens pupil (3 mm behind the front rim). If the pupil is 5 mm behind the rim, the cone is 12.3 mm and the cap makes the corners darker. The check "Shade from the cap" gives the answer.
- **Brightness at the edges.** The pass band of this type of filter moves to shorter wavelengths when the light comes at an angle. The estimate is: full brightness in the centre, one third to one half at the left edge and the right edge, less in the corners. If this is not sufficient, use a long-pass filter of the same size (blocks visible light, lets light above approximately 800 nm through).

## Change the dimensions

1. Open `make_filter_cap.py`.
2. Change the values in the section `PARAMETERS`. For example, set `LENS_BARREL_D` to the measured diameter of the lens front.
3. Run `python3 make_filter_cap.py`. The script needs `numpy`. It uses `matplotlib` for the cross-section, if available.
4. The script writes the STL files and the cross-section again.

## Later

The enclosure of version 1 has no front cover. When a front cover exists, the seats for the filters can be part of it. Then the caps are not necessary.
