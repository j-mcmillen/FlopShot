#!/usr/bin/env python3
"""court.py <board.kicad_pcb> : courtyard overlaps and the gap between courtyards (beginner rule: about 1 mm), and parts
outside the board. Run with KiCad's Python."""
import sys, os, itertools
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pcbnew
from outline import OX, OY, W, H
TO = pcbnew.ToMM
b = pcbnew.LoadBoard(sys.argv[1])
cy = {}
for fp in b.GetFootprints():
    xs, ys = [], []
    for g in fp.GraphicalItems():
        if g.GetLayer() == pcbnew.F_CrtYd:
            bb = g.GetBoundingBox(); xs += [TO(bb.GetLeft()) - OX, TO(bb.GetRight()) - OX]; ys += [TO(bb.GetTop()) - OY, TO(bb.GetBottom()) - OY]
    if xs:
        cy[fp.GetReference()] = (min(xs), min(ys), max(xs), max(ys))
bad = close = 0
for (a, ra), (c, rc) in itertools.combinations(sorted(cy.items()), 2):
    gx = max(rc[0] - ra[2], ra[0] - rc[2]); gy = max(rc[1] - ra[3], ra[1] - rc[3])
    gap = max(gx, gy)
    if gap < 0:
        bad += 1; print('OVERLAP %s %s %.2f' % (a, c, gap))
    elif gap < 0.5 and not (a.startswith(('H', 'FID', 'TP')) or c.startswith(('H', 'FID', 'TP'))):
        close += 1; print('close %s %s %.2f' % (a, c, gap))
for r, q in cy.items():
    if q[0] < 0 or q[1] < 0 or q[2] > W or q[3] > H:
        print('OUTSIDE', r, [round(v, 2) for v in q])
print('courtyards %d, overlaps %d, gaps under 0.5 mm %d' % (len(cy), bad, close))
