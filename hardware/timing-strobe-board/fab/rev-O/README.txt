FlopShot timing and strobe board, revision O: files for manufacture (17-18 December 2026; second layout of 18 December 2026)

REVISION O IS A DESIGN. NO BOARD OF REVISION O EXISTS. NOBODY HAS MEASURED IT.
Revision N is the revision that the owner has (fab/rev-N/). Do not mix the two sets.

Bare board (no assembly service):
- timing-strobe-board-revO-gerbers.zip: 8 Gerber layers and 2 drill files (the same files are in gerbers/).
  F_Cu (.gtl), B_Cu (.gbl), F_Paste (.gtp, for the stencil), F/B_Silkscreen, F/B_Mask, Edge_Cuts (.gm1).
- Board options: 2 layers, 150 x 100 mm, 1.6 mm FR-4, 1 oz copper, any mask colour with white print.
  Surface finish: HASL or ENIG. ENIG is flatter and easier for paste and the fine pins of J1 and U10.
- Order a stencil for the FRONT side only (paste layer F_Paste). There are no parts on the back.
- Do not order assembly. The parts list for a hand-assembly kit is kit-parts-list.csv.

kit-parts-list.csv:
- One line for each LCSC part number: references, quantity for one board, LCSC number, stock and the price read
  from LCSC's product data on 17 and 18 December 2026, LCSC's minimum order quantity and the cost of the line.
- The column "Optional sections" names the parts that you can leave out (cameras C and D, radar ports 1 and 2,
  sync output).
- R21 is C25301 (2.2 ohm 5 %, in stock on 18 December 2026; C17521 had no stock). Any 0805 2.2 ohm resistor fits.
- Read the stock and the price again before you order. The prices change.

placement-smd-front.csv: position and rotation of each surface-mount part (front), as an aid when you place the
parts by hand. It is not for an assembly service. Millimetres from the upper-left corner of the board, y down,
with the emitters at the top edge (second layout).

The assembly procedure is in hardware/docs/assembly-guide-rev-O.md.
