FlopShot K-LC2 radar daughterboard, revision A: files for manufacture (18 December 2026)

THIS BOARD IS A DESIGN. NO BOARD EXISTS. NOBODY HAS MEASURED IT. ONE REVIEW (18 DECEMBER 2026).
It is for the radar ports of the timing and strobe board revision O (also a design).
The files come from the committed board file radar-daughterboard-klc2.kicad_pcb (generator/fab.sh).

Bare board (no assembly service):
- radar-daughterboard-klc2-gerbers.zip: 8 Gerber layers and 2 drill files (the same files are in gerbers/).
  F_Cu (.gtl), B_Cu (.gbl), F_Paste (.gtp, for the stencil), F/B_Silkscreen, F/B_Mask, Edge_Cuts (.gm1).
- Board options: 2 layers, 84 x 70 mm, 1.6 mm FR-4, 1 oz copper, any mask colour with white print.
  Surface finish: HASL or ENIG. ENIG is flatter and easier for paste and the 0.65 mm pins of U3 (PCM1808).
- Order a stencil for the FRONT side only (paste layer F_Paste). There are no parts on the back.
- Do not order assembly. The parts list for a hand-assembly kit is kit-parts-list.csv.

kit-parts-list.csv:
- One line for each LCSC part number: references, quantity for one board, LCSC number, stock and the price read
  from LCSC's product data on 17 December 2026 (parts shared with the main board) or 18 December 2026 (U1, U2, U3, R14,
  U4), LCSC's minimum order quantity and the cost of the line.
- A1 (RFbeam K-LC2-RFB-00D) is not at LCSC: buy it from a distributor (Digi-Key, Mouser). It has no price in this file.
- U4 and C26 are an optional section (identification memory).
- The two keyed IDC sockets of the cable (LCSC C5274610) are in the kit of the main board. The kit lines "(kit) ..." name
  what is bought elsewhere: the ribbon cable (14 conductors, 1.27 mm, for example 3M 3302/14 300SF), 3 M3 screws and
  3 M3 standoffs; and the ground post TP6, a bent wire off-cut.
- R14 is fitted with 0 ohm. 68 ohm 2 W (for example LCSC C7468384) is an option for a 15 V charger only (see the README).
- U4 and C26: fit them only if they are needed (README, section "Connector").
- Measure each conductor of the ribbon cable from end to end before its first use (README, section "Connector").
- Read the stock and the price again before you order. The prices change.

placement-smd-front.csv: position and rotation of each surface-mount part (front), as an aid when you place the
parts by hand. It is not for an assembly service.

Assembly: see the README of the board (section "Assembly") and hardware/docs/assembly-guide-rev-O.md.
