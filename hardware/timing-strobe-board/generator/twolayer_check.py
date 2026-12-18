#!/usr/bin/env python3
"""twolayer_check.py <board.kicad_pcb> : the two-layer criteria of rev O that a script can measure.
- tracks on the back: total length, nets, and any back track inside the strobe block (must be none);
- the back ground fill: how many pieces, and whether the strobe block lies inside one piece;
- the ground vias of the strobe block (each surface-mount ground pad there must reach the back plane)."""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pcbnew
from outline import OX, OY
import route

TO = pcbnew.ToMM
b = pcbnew.LoadBoard(sys.argv[1])
pcbnew.ZONE_FILLER(b).Fill(b.Zones())
STROBE = route.BACK_GND_ONLY


def inside(x, y, boxes):
    return any(x1 <= x <= x2 and y1 <= y <= y2 for x1, y1, x2, y2 in boxes)


back, bad = {}, []
for t in b.GetTracks():
    if t.Type() == pcbnew.PCB_VIA_T or t.GetLayer() != pcbnew.B_Cu:
        continue
    back[t.GetNetname()] = back.get(t.GetNetname(), 0) + TO(t.GetLength())
    for p in (t.GetStart(), t.GetEnd()):
        if inside(TO(p.x) - OX, TO(p.y) - OY, STROBE) and t.GetNetname() != 'GND':
            bad.append(t.GetNetname())
print('back-side track: %.0f mm on %d nets' % (sum(back.values()), len(back)))
print('  longest: ' + ', '.join('%s %.0f mm' % (n, l) for n, l in sorted(back.items(), key=lambda x: -x[1])[:8]))
print('back tracks (not ground) with an end inside the strobe block: %d %s' % (len(bad), sorted(set(bad))))
for z in b.Zones():
    if z.GetIsRuleArea() or z.GetLayer() != pcbnew.B_Cu:
        continue
    polys = z.GetFilledPolysList(pcbnew.B_Cu)
    n = polys.OutlineCount()
    areas = sorted((abs(polys.Outline(i).Area()) / 1e12 for i in range(n)), reverse=True)
    main = max(range(n), key=lambda i: abs(polys.Outline(i).Area()))
    print('back ground fill: %d piece(s); largest %.0f mm2; others %s' % (n, areas[0], [round(a, 1) for a in areas[1:6]]))
    # sample the strobe block on a 1 mm grid: every point that has fill must be in the main piece
    tot = filled = in_main = 0
    for x1, y1, x2, y2 in STROBE:
        x = x1
        while x <= x2:
            y = y1
            while y <= y2:
                pt = pcbnew.VECTOR2I(pcbnew.FromMM(OX + x), pcbnew.FromMM(OY + y))
                tot += 1
                if polys.Contains(pt):
                    filled += 1
                    in_main += polys.Contains(pt, main)
                y += 1.0
            x += 1.0
    print('strobe block, 1 mm grid: %d points, %d with back fill (%.0f %%), %d of them in the main piece'
          % (tot, filled, 100.0 * filled / tot, in_main))
gv = sum(1 for t in b.GetTracks() if t.Type() == pcbnew.PCB_VIA_T and t.GetNetname() == 'GND'
         and inside(TO(t.GetPosition().x) - OX, TO(t.GetPosition().y) - OY, STROBE))
print('ground vias inside the strobe block: %d' % gv)
