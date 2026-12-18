#!/usr/bin/env python3
"""netcheck.py <board.kicad_pcb> : routing checks of rev O (second layout, after its review). Prints the numbers; the exit
status is 1 if a limit is not met.

Limits (fail the run):
- /GATE_DRV (the gate driver input, after the flash limiter and C103): routed length under 10 mm, and no copper of a net
  other than GND nearer than 1.0 mm (edge to edge) to it, outside the footprints of U1, C103 and R34.
- The antenna area of the controller board (route.ANTENNA): no via; track length not more than in the first layout
  (67 mm front, 11 mm back).
- /DRV_VDD (the driver supply): no track on the back.
- /R1_MCLK (12.288 MHz) and /FSIN_A_CMD (camera A trigger): 1.0 mm or more apart.
Reported only:
- the lengths of /GATE_DRV, /DRV_VDD, /FSIN_A_CMD, /R1_MCLK, /GATE_LOGIC;
- the longest chain of back-side track of each net (connected back segments); signal nets over 10 mm are listed;
- back /I2C_SCL under front radar 2 tracks (/R2_*);
- the nearest copper of the microphone analog nets to the strobe power copper and to /GATE_LOGIC."""
import sys, os, math
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pcbnew
from outline import OX, OY
import route

T = pcbnew.ToMM
GUARD_NET, GUARD_MM, GUARD_REFS = '/GATE_DRV', 1.0, ('U1', 'C103', 'R34')
ANT_MAX_F, ANT_MAX_B = 67.0, 11.0          # first layout (3b9abde), measured by the review
SUPPLY = ('GND', '+15V', '+5V', '+3V3', '/VBUS', '/VIN_F', '/VBANK', '/R1_15V', '/R2_15V', '/R1_15VF', '/R2_15VF',
          '/R1_5V', '/R2_5V', '/R1_3V3', '/R2_3V3', '/DRV_VDD', '/MIC_VDD')
STROBE_POWER = ('/VBANK', '/SW', '/ISENSE', '/SNUB', '/GATE_Q', '/STR1_', '/STR2_', '/STR3_', '/STR4_', '/STR5_', '/STR6_')
MIC_ANALOG = ('/MIC_OUT', '/MIC_AP', '/MIC_AN', '/MIC_AMP', '/MIC_AG', '/MIC_SIG', '/MIC_IN', '/MIC_VB', '/MIC_GM', '/MIC_GH')


def seg_pts(t, step=0.05):
    a, b = t.GetStart(), t.GetEnd()
    ax, ay, bx, by = T(a.x) - OX, T(a.y) - OY, T(b.x) - OX, T(b.y) - OY
    n = max(1, int(math.hypot(bx - ax, by - ay) / step))
    return [(ax + (bx - ax) * i / n, ay + (by - ay) * i / n) for i in range(n + 1)]


def items(b):
    """Copper items as (net, layer set, kind, points, half width)."""
    out = []
    for t in b.GetTracks():
        n = t.GetNetname()
        if t.Type() == pcbnew.PCB_VIA_T:
            p = t.GetPosition()
            out.append((n, {pcbnew.F_Cu, pcbnew.B_Cu}, 'via', [(T(p.x) - OX, T(p.y) - OY)], T(t.GetWidth(pcbnew.F_Cu)) / 2, None))
        else:
            out.append((n, {t.GetLayer()}, 'track', seg_pts(t), T(t.GetWidth()) / 2, t))
    for fp in b.GetFootprints():
        for p in fp.Pads():
            bb = p.GetBoundingBox()
            x1, y1, x2, y2 = T(bb.GetLeft()) - OX, T(bb.GetTop()) - OY, T(bb.GetRight()) - OX, T(bb.GetBottom()) - OY
            pts = [(x1 + (x2 - x1) * i / 6, y1 + (y2 - y1) * j / 6) for i in range(7) for j in range(7)
                   if i in (0, 6) or j in (0, 6)]
            ls = {pcbnew.F_Cu, pcbnew.B_Cu} if p.GetAttribute() == pcbnew.PAD_ATTRIB_PTH else {pcbnew.F_Cu}
            out.append((p.GetNetname(), ls, 'pad ' + fp.GetReference(), pts, 0.0, None))
    return out


def courtyard(fp):
    xs, ys = [], []
    for g in fp.GraphicalItems():
        if g.GetLayer() == pcbnew.F_CrtYd:
            bb = g.GetBoundingBox(); xs += [bb.GetLeft(), bb.GetRight()]; ys += [bb.GetTop(), bb.GetBottom()]
    return (T(min(xs)) - OX, T(min(ys)) - OY, T(max(xs)) - OX, T(max(ys)) - OY)


def inside(p, boxes):
    return any(x1 <= p[0] <= x2 and y1 <= p[1] <= y2 for x1, y1, x2, y2 in boxes)


def length(b, net, layer=None):
    return sum(T(t.GetLength()) for t in b.GetTracks()
               if t.GetNetname() == net and t.Type() != pcbnew.PCB_VIA_T and (layer is None or t.GetLayer() == layer))


def gap(A, Bs, skip=()):
    """Smallest edge gap between item A and the items Bs (same layer), points inside 'skip' boxes left out."""
    import numpy as np
    na, la, ka, pa, ha, _ = A
    P = np.array([p for p in pa if not inside(p, skip)] or [(9e6, 9e6)])
    best = (9e9, None, None)
    for nb, lb, kb, pb, hb, _ in Bs:
        if not (la & lb):
            continue
        Q = np.array([q for q in pb if not inside(q, skip)] or [(-9e6, -9e6)])
        lim = best[0] + 1.0 if best[0] < 1e8 else 1e9        # boxes further than the best gap so far are left out
        if (Q[:, 0].min() > P[:, 0].max() + lim or Q[:, 0].max() < P[:, 0].min() - lim or
                Q[:, 1].min() > P[:, 1].max() + lim or Q[:, 1].max() < P[:, 1].min() - lim):
            continue
        D = np.hypot(P[:, None, 0] - Q[None, :, 0], P[:, None, 1] - Q[None, :, 1]) - ha - hb
        k = np.unravel_index(np.argmin(D), D.shape)
        if D[k] < best[0]:
            best = (float(D[k]), (nb, kb), (round(float(P[k[0], 0]), 2), round(float(P[k[0], 1]), 2)))
    return best


def chains(b, net):
    """Connected chains of back-side track of a net (segments that share an end), with their lengths."""
    segs = [t for t in b.GetTracks() if t.GetNetname() == net and t.Type() != pcbnew.PCB_VIA_T and t.GetLayer() == pcbnew.B_Cu]
    ends = [((round(T(t.GetStart().x), 3), round(T(t.GetStart().y), 3)), (round(T(t.GetEnd().x), 3), round(T(t.GetEnd().y), 3))) for t in segs]
    parent = list(range(len(segs)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]; i = parent[i]
        return i
    where = {}
    for i, (a, c) in enumerate(ends):
        for p in (a, c):
            if p in where:
                parent[find(i)] = find(where[p])
            else:
                where[p] = i
    out = {}
    for i, t in enumerate(segs):
        out.setdefault(find(i), [0.0, []])
        out[find(i)][0] += T(t.GetLength())
        out[find(i)][1] += [ends[i][0], ends[i][1]]
    return sorted(((L, (min(p[0] for p in ps) - OX, min(p[1] for p in ps) - OY, max(p[0] for p in ps) - OX, max(p[1] for p in ps) - OY))
                   for L, ps in out.values()), reverse=True)


def main(path):
    b = pcbnew.LoadBoard(path)
    fps = {f.GetReference(): f for f in b.GetFootprints()}
    it = items(b)
    fail = []
    # ---- /GATE_DRV
    L = length(b, GUARD_NET)
    skip = [courtyard(fps[r]) for r in GUARD_REFS]
    gd = [x for x in it if x[0] == GUARD_NET and x[2] != 'pad ' and not x[2].startswith('pad')]
    others = [x for x in it if x[0] not in (GUARD_NET, 'GND')]
    worst = min((gap(a, others, skip) for a in gd), key=lambda g: g[0])
    print('/GATE_DRV: %.1f mm routed; nearest other copper outside U1, C103, R34: %.2f mm (%s %s at %s)'
          % (L, worst[0], worst[1][0] if worst[1] else '-', worst[1][1] if worst[1] else '', worst[2]))
    if L >= 10.0:
        fail.append('/GATE_DRV is %.1f mm long (limit 10 mm)' % L)
    if worst[0] < GUARD_MM - 0.005:
        fail.append('/GATE_DRV has %s %.2f mm from it (limit %.1f mm)' % (worst[1], worst[0], GUARD_MM))
    # ---- lengths
    for n in ('/DRV_VDD', '/FSIN_A_CMD', '/R1_MCLK', '/GATE_LOGIC', '/IO12', '/IO13', '/IO14'):
        print('%-12s %.1f mm (back %.1f mm)' % (n, length(b, n), length(b, n, pcbnew.B_Cu)))
    if length(b, '/DRV_VDD', pcbnew.B_Cu) > 0.0:
        fail.append('/DRV_VDD has a back track')
    # ---- MCLK against the camera A trigger
    a = [x for x in it if x[0] == '/R1_MCLK' and x[2] == 'track']
    f = [x for x in it if x[0] == '/FSIN_A_CMD' and x[2] == 'track']
    g = min((gap(x, f) for x in a), key=lambda q: q[0]) if a and f else (9e9, None, None)
    print('/R1_MCLK to /FSIN_A_CMD: %.2f mm at %s' % (g[0], g[2]))
    if g[0] < 1.0 - 0.005:
        fail.append('/R1_MCLK is %.2f mm from /FSIN_A_CMD (limit 1.0 mm)' % g[0])
    # ---- antenna area
    x1, y1, x2, y2 = route.ANTENNA
    lf = lb = 0.0
    nets = set()
    for t in b.GetTracks():
        if t.Type() == pcbnew.PCB_VIA_T:
            continue
        pts = seg_pts(t, 0.1)
        n_in = sum(1 for p in pts if x1 <= p[0] <= x2 and y1 <= p[1] <= y2)
        if n_in:
            l = T(t.GetLength()) * n_in / len(pts)
            nets.add(t.GetNetname())
            if t.GetLayer() == pcbnew.F_Cu:
                lf += l
            else:
                lb += l
    nv = sum(1 for t in b.GetTracks() if t.Type() == pcbnew.PCB_VIA_T
             and x1 <= T(t.GetPosition().x) - OX <= x2 and y1 <= T(t.GetPosition().y) - OY <= y2)
    print('antenna area x %.1f-%.1f, y %.1f-%.1f: front %.1f mm, back %.1f mm, vias %d; nets %s'
          % (x1, x2, y1, y2, lf, lb, nv, sorted(nets)))
    if nv:
        fail.append('%d via(s) in the antenna area' % nv)
    if lf > ANT_MAX_F or lb > ANT_MAX_B:
        fail.append('antenna area: %.1f mm front, %.1f mm back (first layout 67 / 11 mm)' % (lf, lb))
    # ---- back chains
    netnames = sorted({t.GetNetname() for t in b.GetTracks() if t.GetLayer() == pcbnew.B_Cu and t.Type() != pcbnew.PCB_VIA_T})
    total = sum(T(t.GetLength()) for t in b.GetTracks() if t.Type() != pcbnew.PCB_VIA_T and t.GetLayer() == pcbnew.B_Cu)
    print('back track: %.0f mm on %d nets' % (total, len(netnames)))
    longest = []
    for n in netnames:
        c = chains(b, n)
        if c:
            longest.append((c[0][0], n, c[0][1], len(c)))
    longest.sort(reverse=True)
    sig = [x for x in longest if x[1] not in SUPPLY]
    print('longest back chain of each net (mm): ' + ', '.join('%s %.1f' % (n, L) for L, n, _, _ in longest))
    print('signal nets with a back chain over 10 mm: %d' % sum(1 for x in sig if x[0] > 10.0))
    for L, n, bb, k in sig:
        if L > 10.0:
            print('  %-14s %.1f mm, from (%.1f, %.1f) to (%.1f, %.1f)' % (n, L, *bb))
    # ---- I2C_SCL under radar 2
    scl = [x for x in it if x[0] == '/I2C_SCL' and x[2] == 'track' and pcbnew.B_Cu in x[1]]
    r2 = [x for x in it if x[0].startswith('/R2_') and x[2] == 'track' and pcbnew.F_Cu in x[1]]
    under = 0.0
    for x in scl:
        for p in x[3]:
            if any(math.hypot(p[0] - q[0], p[1] - q[1]) < 0.5 for y in r2 for q in y[3]):
                under += 0.05
    print('back /I2C_SCL within 0.5 mm under front /R2_* tracks: %.1f mm' % under)
    # ---- microphone
    mic = [x for x in it if x[0].startswith(MIC_ANALOG) and x[2] == 'track']
    pw = [x for x in it if x[0].startswith(STROBE_POWER) and x[2] == 'track']
    gl = [x for x in it if x[0] == '/GATE_LOGIC' and x[2] == 'track']
    if mic:
        g1 = min((gap(x, pw) for x in mic), key=lambda q: q[0])
        g2 = min((gap(x, gl) for x in mic), key=lambda q: q[0]) if gl else (9e9, None, None)
        print('microphone analog copper: %.1f mm from the strobe power copper (%s), %.1f mm from /GATE_LOGIC (%s)'
              % (g1[0], g1[1], g2[0], g2[1]))
    for m in fail:
        print('FAIL', m)
    print('netcheck: %s' % ('FAIL' if fail else 'pass'))
    return 1 if fail else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1]))
