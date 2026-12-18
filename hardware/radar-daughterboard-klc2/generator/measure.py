#!/usr/bin/env python3
"""measure.py <board> : numbers for the README. Length and vias of the module outputs and the amplifier nets, the smallest
distance from any clock or data copper (tracks, vias, pads) to any analog input copper, the copper of other nets on the back
under the amplifier and the converter, and the filled zones. Run with KiCad's Python."""
import sys, os, math
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pcbnew
from outline import OX, OY
TO = pcbnew.ToMM
b = pcbnew.LoadBoard(sys.argv[1])
DIGITAL = ('/MCLK', '/BCLK', '/WS', '/ADC_DOUT', '/DATA', '/SDA', '/SCL')
ANALOG_IN = ('/RAD_Q', '/RAD_I', '/RAD_QP', '/RAD_IP', '/RAD_QN', '/RAD_IN', '/RAD_VCO', '/RAD_QG', '/RAD_IG', '/RAD_REF', '/RAD_VB')
ANALOG_OUT = ('/RAD_QA', '/RAD_IA', '/RAD_QS', '/RAD_IS', '/ADC_L', '/ADC_R')


def shapes(nets):
    out = []
    for t in b.GetTracks():
        if t.GetNetname() in nets:
            if t.Type() == pcbnew.PCB_VIA_T:
                out.append((t.GetNetname(), {pcbnew.F_Cu, pcbnew.B_Cu}, t.GetEffectiveShape(pcbnew.F_Cu)))
            else:
                out.append((t.GetNetname(), {t.GetLayer()}, t.GetEffectiveShape()))
    for fp in b.GetFootprints():
        for p in fp.Pads():
            if p.GetNetname() in nets:
                ls = {l for l in (pcbnew.F_Cu, pcbnew.B_Cu) if p.IsOnLayer(l)}
                out.append((p.GetNetname() + ' ' + fp.GetReference(), ls, p.GetEffectiveShape(pcbnew.F_Cu)))
    return out


def mindist(a, bb):
    best = (1e9, None, None)
    for na, la, sa in a:
        for nb, lb, sb in bb:
            if not (la & lb):
                continue
            d = sa.GetClearance(sb) if hasattr(sa, 'GetClearance') else None
            if d is None:
                continue
            d = TO(d)
            if d < best[0]:
                best = (d, na, nb)
    return best


def length(net):
    L = v = 0
    for t in b.GetTracks():
        if t.GetNetname() == net:
            if t.Type() == pcbnew.PCB_VIA_T:
                v += 1
            else:
                L += TO(t.GetLength())
    return L, v


for n in ('/RAD_Q', '/RAD_I', '/RAD_QP', '/RAD_IP', '/RAD_QN', '/RAD_IN', '/RAD_QA', '/RAD_IA', '/ADC_L', '/ADC_R', '/MCLK', '/BCLK', '/WS', '/DATA'):
    L, v = length(n)
    print('%-10s %5.1f mm, %d vias' % (n, L, v))
d = mindist(shapes(DIGITAL), shapes(ANALOG_IN))
print('smallest distance clock/data copper to analog input copper (same layer): %.2f mm (%s - %s)' % d)
d = mindist(shapes(DIGITAL), shapes(ANALOG_OUT))
print('smallest distance clock/data copper to amplifier output / converter input copper (same layer): %.2f mm (%s - %s)' % d)
j1 = b.FindFootprintByReference('J1')
inp = shapes(('/RAD_Q', '/RAD_I', '/RAD_QP', '/RAD_IP'))
c = min(math.hypot(TO(p.GetPosition().x - j1.GetPosition().x), TO(p.GetPosition().y - j1.GetPosition().y)) for p in j1.Pads())
best = 1e9
for p in j1.Pads():
    for _, _, s in inp:
        best = min(best, TO(s.GetClearance(p.GetEffectiveShape(pcbnew.F_Cu))))
print('smallest distance module output / amplifier input copper to a pin of J1: %.1f mm' % best)
# back copper of other nets under U2 and U3
for ref in ('U2', 'U3', 'A1'):
    fp = b.FindFootprintByReference(ref)
    bb = fp.GetBoundingBox(False)
    bb.Inflate(pcbnew.FromMM(1.0))
    names = set()
    for t in b.GetTracks():
        if t.Type() != pcbnew.PCB_VIA_T and t.GetLayer() == pcbnew.B_Cu and t.GetNetname() != 'GND':
            if bb.Intersects(t.GetBoundingBox()):
                names.add(t.GetNetname())
    print('back tracks of other nets than GND within 1 mm of %s: %s' % (ref, sorted(names) or 'none'))
for z in b.Zones():
    if z.GetIsRuleArea():
        continue
    for l in (pcbnew.F_Cu, pcbnew.B_Cu):
        if z.IsOnLayer(l):
            fp_ = z.GetFilledPolysList(l)
            area = sum(abs(fp_.Outline(i).Area()) for i in range(fp_.OutlineCount())) / 1e12
            print('zone %-20s %s filled: %d polygons, %.0f mm2' % (z.GetZoneName(), b.GetLayerName(l), fp_.OutlineCount(), area))
# total copper track length of RAD_REF (sum of the lengths of all its track segments, both layers, vias not counted)
L, v = length('/RAD_REF')
print('RAD_REF: %.1f mm of track (sum of all segments), %d vias' % (L, v))
# every back track that is not ground: net, length, and the box it covers (board coordinates, mm)
for t in sorted(b.GetTracks(), key=lambda t: t.GetNetname()):
    if t.Type() != pcbnew.PCB_VIA_T and t.GetLayer() == pcbnew.B_Cu and t.GetNetname() != 'GND':
        bb = t.GetBoundingBox()
        print('back track %-10s %5.1f mm  x %.1f..%.1f  y %.1f..%.1f' % (t.GetNetname(), TO(t.GetLength()), TO(bb.GetLeft()) - OX,
              TO(bb.GetRight()) - OX, TO(bb.GetTop()) - OY, TO(bb.GetBottom()) - OY))
# distances to the module outline (its silkscreen outline = the module body, 25 x 25 mm)
a1 = b.FindFootprintByReference('A1')
xs, ys = [], []
for g in a1.GraphicalItems():
    if g.GetLayer() == pcbnew.F_Fab and g.GetClass() == 'PCB_SHAPE':
        bb = g.GetBoundingBox(); xs += [TO(bb.GetLeft()), TO(bb.GetRight())]; ys += [TO(bb.GetTop()), TO(bb.GetBottom())]
body = (min(xs) - OX, min(ys) - OY, max(xs) - OX, max(ys) - OY)
print('module body (Fab outline): x %.2f..%.2f, y %.2f..%.2f' % (body[0], body[2], body[1], body[3]))
for ref, pad in (('U1', '2'), ('J1', None)):
    fp = b.FindFootprintByReference(ref)
    if pad:
        bb = [p for p in fp.Pads() if p.GetNumber() == pad][0].GetBoundingBox()
    else:
        bb = fp.GetBoundingBox(False)
    print('%s %s left edge x %.2f: %.1f mm from the module body' % (ref, 'tab pad' if pad else 'body', TO(bb.GetLeft()) - OX, TO(bb.GetLeft()) - OX - body[2]))
