#!/usr/bin/env python3
"""Find free positions for the rev G parts. Reads the courtyards of a placed board, adds keep-outs, then puts each new
part at the free spot nearest its target. Prints a table; the positions are then written into pcbgen.py by hand.
Usage: python3 place_new.py <placed.kicad_pcb>"""
import sys, math, pcbnew

b = pcbnew.LoadBoard(sys.argv[1]); mm = pcbnew.ToMM
OX = OY = 100.0
MOVED = {'R100', 'R99', 'TP5'}                     # re-placed in rev G
boxes = []
for fp in b.GetFootprints():
    if fp.GetReference() in MOVED:
        continue
    xs, ys = [], []
    for g in fp.GraphicalItems():
        if g.GetLayer() == pcbnew.F_CrtYd:
            bb = g.GetBoundingBox(); xs += [bb.GetLeft(), bb.GetRight()]; ys += [bb.GetTop(), bb.GetBottom()]
    if not xs:
        bb = fp.GetBoundingBox(False, False); xs = [bb.GetLeft(), bb.GetRight()]; ys = [bb.GetTop(), bb.GetBottom()]
    boxes.append((fp.GetReference(), mm(min(xs)) - OX, mm(min(ys)) - OY, mm(max(xs)) - OX, mm(max(ys)) - OY))
# hand-drawn copper and locked tracks: keep new parts off them
for t in b.GetTracks():
    if t.GetClass() == 'PCB_VIA':
        x, y, r = mm(t.GetPosition().x) - OX, mm(t.GetPosition().y) - OY, mm(t.GetWidth()) / 2 + 0.2
        boxes.append(('via', x - r, y - r, x + r, y + r))
    else:
        w = mm(t.GetWidth()) / 2 + 0.2
        x1, y1, x2, y2 = mm(t.GetStart().x) - OX, mm(t.GetStart().y) - OY, mm(t.GetEnd().x) - OX, mm(t.GetEnd().y) - OY
        boxes.append(('trk', min(x1, x2) - w, min(y1, y2) - w, max(x1, x2) + w, max(y1, y2) + w))
KEEP = [('supermini', 40.3, 45.3, 59.7, 70.2), ('caution text', 82.6, 27.8, 99.7, 37.3),
        ('strobe', 37.3, 8.6, 62.7, 37.0), ('strobe', 31.0, 0.5, 69.0, 8.6), ('strobe', 17.0, 0.5, 31.0, 12.7),
        ('strobe', 69.0, 0.5, 83.0, 12.7), ('usb plug', 42.5, 70.2, 57.5, 100.0)]
boxes += KEEP
MARGIN = 0.25

# ref: (width, height at rotation 0, target x, target y, rotations allowed, anchor offset of the footprint origin from box centre)
NEW = [
    ('J13', 10.9, 5.5, 94.5, 58.0, (90,)), ('J12', 3.6, 16.3, 97.0, 72.0, (0,)),
    ('D7', 4.7, 2.3, 87.6, 43.4, (90,)), ('R101', 4.56, 2.24, 79.0, 46.9, (0,)), ('R34', 2.96, 1.46, 82.3, 44.4, (0,)),
    ('C103', 2.96, 1.46, 85.2, 41.5, (90,)),
    ('J10', 3.6, 8.65, 78.0, 52.5, (0, 90)), ('J11', 3.6, 8.65, 35.5, 44.0, (90, 0)), ('U15', 4.1, 3.4, 92.8, 70.4, (0, 90)),
    ('R102', 2.96, 1.46, 61.0, 59.6, (0, 90)), ('JP7', 2.96, 1.46, 20.4, 25.6, (0, 90)),
    ('R103', 2.96, 1.46, 34.5, 25.6, (90,)), ('R104', 2.96, 1.46, 33.3, 41.1, (0, 90)), ('C104', 2.96, 1.46, 36.7, 41.1, (0, 90)),
    ('C105', 2.96, 1.46, 92.8, 73.4, (0, 90)), ('R107', 2.96, 1.46, 93.6, 66.9, (90, 0)), ('R108', 2.96, 1.46, 91.0, 64.6, (0, 90)),
    ('JP8', 2.96, 1.46, 98.4, 61.4, (90, 0)), ('R105', 2.96, 1.46, 93.3, 75.2, (0, 90)), ('R106', 2.96, 1.46, 93.3, 77.0, (0, 90)),
    ('R109', 2.96, 1.46, 17.6, 46.6, (0, 90)), ('R111', 2.96, 1.46, 19.6, 51.5, (0, 90)),
    ('R110', 2.96, 1.46, 88.6, 53.2, (0, 90)), ('R112', 2.96, 1.46, 88.6, 55.4, (0, 90)),
    ('R100', 2.96, 1.46, 39.2, 54.4, (90, 0)), ('R99', 2.96, 1.46, 39.2, 51.0, (90, 0)),
    ('TP5', 2.5, 2.5, 86.5, 70.6, (0,)), ('TP17', 2.5, 2.5, 76.0, 51.5, (0,)), ('TP18', 2.5, 2.5, 60.8, 72.0, (0,)),
    ('TP19', 2.5, 2.5, 40.3, 78.5, (0,)), ('TP20', 2.5, 2.5, 60.5, 78.0, (0,)), ('TP21', 2.5, 2.5, 38.4, 47.8, (0,)),
    ('TP22', 2.5, 2.5, 89.8, 51.0, (0,)),
    ('TP23', 3.0, 3.0, 70.9, 46.0, (0,)), ('TP24', 3.0, 3.0, 54.0, 42.6, (0,)), ('TP25', 3.0, 3.0, 61.0, 75.0, (0,)),
    ('TP26', 3.0, 3.0, 29.7, 63.0, (0,)),
    ('TH1', 2.6, 2.6, 10.5, 10.5, (0,)), ('TH2', 2.6, 2.6, 89.5, 13.0, (0,)), ('TH3', 2.6, 2.6, 12.5, 94.5, (0,)),
]


def free(x1, y1, x2, y2):
    if x1 < 0.5 or y1 < 0.5 or x2 > 99.5 or y2 > 99.5:
        return False
    for (_, a, c, d, e) in boxes:
        if x1 < d + MARGIN and a < x2 + MARGIN and y1 < e + MARGIN and c < y2 + MARGIN:
            return False
    return True


for ref, w, h, tx, ty, rots in NEW:
    best = None
    for rot in rots:
        ww, hh = (w, h) if rot in (0, 180) else (h, w)
        for i in range(-60, 61):
            for j in range(-60, 61):
                x, y = tx + i * 0.2, ty + j * 0.2
                d = math.hypot(i, j) * 0.2 + (0.0 if rot == rots[0] else 0.5)
                if best is not None and d >= best[0]:
                    continue
                if free(x - ww / 2, y - hh / 2, x + ww / 2, y + hh / 2):
                    best = (d, x, y, rot, ww, hh)
    if best is None:
        print('%-5s NO ROOM near (%.1f, %.1f)' % (ref, tx, ty)); continue
    d, x, y, rot, ww, hh = best
    boxes.append((ref, x - ww / 2, y - hh / 2, x + ww / 2, y + hh / 2))
    print('%-5s centre (%6.2f, %6.2f) rot %3d  box x %6.2f..%6.2f y %6.2f..%6.2f  moved %.1f mm from target' % (
        ref, x, y, rot, x - ww / 2, x + ww / 2, y - hh / 2, y + hh / 2, d))
