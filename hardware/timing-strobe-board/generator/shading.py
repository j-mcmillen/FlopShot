#!/usr/bin/env python3
"""shading.py <board.kicad_pcb> : which parts can shade the IR emitters (second layout of rev O).

For each part taller than the emitters, the script finds the smallest distance in the board plane from the body of any
emitter (3.8 x 3.8 mm) to the part (its courtyard, a little larger than the body, so the result is on the safe side).
A ray that leaves the top of an emitter at the angle t from the emitter axis passes the top edge of the part when
  tan(t) = d / (h - h_e)        d: distance in the board plane, h: height of the part, h_e: height of the emitter top.
Below that angle nothing is in the way. The beam must be free to 45 degrees (the half-intensity angle of the emitters).
The heights are typical heights of the part types (data sheets and standard parts), not measured on the real parts.
Prints a table; the exit status is 1 if a part shades the beam inside 45 degrees."""
import math, sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pcbnew
from outline import OX, OY

H_E = 2.29          # top of the emitter body above the board (JNJ 3838, rev M mechanical review)
EMITTERS = ['D%d' % i for i in range(10, 22)]
# reference: (height above the board in mm, what the height is)
HEIGHT = {
    'C3': (16.0, '1000 uF can, 10 x 16 mm (BOM)'), 'C4': (16.0, '1000 uF can, 10 x 16 mm (BOM)'),
    'J2': (17.5, 'socket strip 8.5 + controller board + USB plug'), 'J3': (17.5, 'socket strip 8.5 + controller board + USB plug'),
    'J14': (15.0, 'box header 8.9 + IDC plug'), 'J15': (15.0, 'box header 8.9 + IDC plug'),
    'J4': (6.0, 'JST PH side entry + plug'), 'J5': (6.0, 'JST PH side entry + plug'), 'J7': (6.0, 'JST PH side entry + plug'),
    'J8': (6.0, 'JST PH side entry + plug'), 'J13': (8.0, 'JST PH vertical + plug'),
    'J10': (9.0, 'pin header 8.5 + shunt'), 'J12': (16.5, 'pin header + jumper wires'), 'J6': (16.5, 'pin header + jumper wires'),
    'J9': (9.0, 'pin header 8.5 + shunt'), 'J1': (4.9, 'USB-C receptacle 3.3 with plug (6.5 thick, centre 1.65)'),
    'MK1': (7.0, 'electret capsule on its leads'), 'RV1': (10.0, 'trimmer 3296W'),
    'H1': (3.0, 'M3 screw head'), 'H2': (3.0, 'M3 screw head'), 'H3': (3.0, 'M3 screw head'), 'H4': (3.0, 'M3 screw head'),
}
EXTRA = {'C3': 20.0, 'C4': 20.0}     # a second height to show: LCSC's text for C48935382 gives 20 mm in one place


def rect_dist(a, b):
    dx = max(b[0] - a[2], a[0] - b[2], 0.0)
    dy = max(b[1] - a[3], a[1] - b[3], 0.0)
    return math.hypot(dx, dy)


def courtyard(fp):
    xs, ys = [], []
    for g in fp.GraphicalItems():
        if g.GetLayer() == pcbnew.F_CrtYd:
            bb = g.GetBoundingBox()
            xs += [bb.GetLeft(), bb.GetRight()]; ys += [bb.GetTop(), bb.GetBottom()]
    if not xs:
        bb = fp.GetBoundingBox(False, False)
        xs, ys = [bb.GetLeft(), bb.GetRight()], [bb.GetTop(), bb.GetBottom()]
    T = pcbnew.ToMM
    return (T(min(xs)) - OX, T(min(ys)) - OY, T(max(xs)) - OX, T(max(ys)) - OY)


def main(path):
    b = pcbnew.LoadBoard(path)
    fps = {fp.GetReference(): fp for fp in b.GetFootprints()}
    em = []
    for r in EMITTERS:
        p = fps[r].GetPosition()
        x, y = pcbnew.ToMM(p.x) - OX, pcbnew.ToMM(p.y) - OY
        em.append((r, (x - 1.9, y - 1.9, x + 1.9, y + 1.9)))
    ex = [q[1] for q in em]
    print('emitter rows: x %.1f to %.1f, y %.1f to %.1f; centre (%.2f, %.2f)' % (
        min(q[0] for q in ex), max(q[2] for q in ex), min(q[1] for q in ex), max(q[3] for q in ex),
        (min(q[0] for q in ex) + max(q[2] for q in ex)) / 2, (min(q[1] for q in ex) + max(q[3] for q in ex)) / 2))
    rows, bad = [], 0
    for ref, (h, what) in sorted(HEIGHT.items()):
        if ref not in fps:
            continue
        c = courtyard(fps[ref])
        d, near = min((rect_dist(c, e), r) for r, e in em)
        t = math.degrees(math.atan2(d, h - H_E))
        rows.append((t, ref, h, what, d, near))
        bad += t < 45.0
    print('%-5s %6s %8s %7s  %s' % ('part', 'h mm', 'd mm', 'angle', 'nearest emitter, height used'))
    for t, ref, h, what, d, near in sorted(rows):
        flag = '  SHADES INSIDE 45 DEG' if t < 45.0 else ''
        print('%-5s %6.1f %8.1f %6.1f%s  %s, %s%s' % (ref, h, d, t, chr(176), near, what, flag))
        if ref in EXTRA:
            t2 = math.degrees(math.atan2(d, EXTRA[ref] - H_E))
            print('%-5s %6.1f %8.1f %6.1f%s  (if the can is %.0f mm tall)' % ('', EXTRA[ref], d, t2, chr(176), EXTRA[ref]))
    print('parts that shade the beam inside 45 degrees: %d' % bad)
    return bad


if __name__ == '__main__':
    sys.exit(1 if main(sys.argv[1]) else 0)
