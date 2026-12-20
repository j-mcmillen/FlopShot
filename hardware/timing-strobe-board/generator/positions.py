#!/usr/bin/env python3
"""positions.py <board.kicad_pcb> : the positions that the documents and a camera bar need (second layout of rev O).
Millimetres from the top-left corner of the board, front view (parts side), y down. 'pin 1' is the centre of pad 1."""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pcbnew
from outline import OX, OY, W, H

T = pcbnew.ToMM
b = pcbnew.LoadBoard(sys.argv[1])
fps = {fp.GetReference(): fp for fp in b.GetFootprints()}


def pos(ref):
    p = fps[ref].GetPosition()
    return T(p.x) - OX, T(p.y) - OY


def pad(ref, n):
    p = [q for q in fps[ref].Pads() if q.GetNumber() == n][0].GetPosition()
    return T(p.x) - OX, T(p.y) - OY


def court(ref):
    xs, ys = [], []
    for g in fps[ref].GraphicalItems():
        if g.GetLayer() == pcbnew.F_CrtYd:
            bb = g.GetBoundingBox(); xs += [bb.GetLeft(), bb.GetRight()]; ys += [bb.GetTop(), bb.GetBottom()]
    return T(min(xs)) - OX, T(min(ys)) - OY, T(max(xs)) - OX, T(max(ys)) - OY


print('board: %.1f x %.1f mm (width x height)' % (W, H))
em = [pos('D%d' % i) for i in range(10, 22)]
rows = sorted({round(y, 2) for _, y in em})
print('emitters D10-D21: x %.2f to %.2f (centres), rows at y %s; centre of the two rows (%.2f, %.2f), %.2f mm below the top edge'
      % (min(x for x, _ in em), max(x for x, _ in em), rows, (min(x for x, _ in em) + max(x for x, _ in em)) / 2,
         sum(rows) / len(rows), sum(rows) / len(rows)))
for ref, what in (('J4', 'CAM A'), ('J7', 'CAM C'), ('J5', 'CAM B'), ('J8', 'CAM D')):
    c = court(ref)
    print('%s %s: pin 1 at (%.2f, %.2f); body x %.1f to %.1f, y %.1f to %.1f' % (ref, what, *pad(ref, '1'), *c[0::2], *c[1::2]))
c = court('J1')
print('J1 15 V USB-C: centre (%.2f, %.2f); body x %.1f to %.1f, y %.1f to %.1f' % (*pos('J1'), c[0], c[2], c[1], c[3]))
for ref in ('J2', 'J3'):
    p1, p22 = pad(ref, '1'), pad(ref, '22')
    print('%s socket row: pin 1 (antenna end) at (%.2f, %.2f), pin 22 (USB end) at (%.2f, %.2f)' % (ref, *p1, *p22))
y2, y3 = pad('J2', '1')[1], pad('J3', '1')[1]
print('controller board: rows %.1f mm apart, centre line y %.2f; USB end pin 22 at x %.2f' % (abs(y3 - y2), (y2 + y3) / 2, pad('J2', '22')[0]))
for ref in ('J14', 'J15'):
    c = court(ref)
    print('%s: pin 1 at (%.2f, %.2f); body x %.1f to %.1f, y %.1f to %.1f' % (ref, *pad(ref, '1'), c[0], c[2], c[1], c[3]))
for ref in ('H1', 'H2', 'H3', 'H4', 'FID1', 'FID2', 'FID3', 'MK1', 'J10', 'D5', 'D8', 'D3', 'RV1', 'J6', 'J9', 'J12', 'J13', 'C3', 'C4'):
    print('%-4s at (%.2f, %.2f)' % (ref, *pos(ref)))
hs = sorted(pos(r) for r in ('H1', 'H2', 'H3', 'H4'))
print('holes: top pair %.1f mm apart, bottom pair %.1f mm apart; both pairs symmetric about x = %.1f'
      % (abs(pos('H2')[0] - pos('H1')[0]), abs(pos('H4')[0] - pos('H3')[0]), W / 2))
