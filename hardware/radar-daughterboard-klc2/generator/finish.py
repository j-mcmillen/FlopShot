#!/usr/bin/env python3
"""Silkscreen for the routed K-LC2 radar daughterboard (beginner assembly): each part's reference and value beside it, block
names, the optional section, the port pin names, polarity marks, test point names and the beam axis of the radar module.
A copy of the main board's finish.py (rev O), with the settings of this board.
Usage: python finish.py <routed.kicad_pcb> <out.kicad_pcb>"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pcbnew
from outline import OX, OY, W, H, XL, XR, REV, S as SC

MM, TO = pcbnew.FromMM, pcbnew.ToMM
LABEL = (1.0, 0.15)            # reference and value: 1.0 mm (JLCPCB recommends 1.0 mm, 0.15 mm stroke)
SMALL = (1.0, 0.15)            # rev O fix of the review: no text under 1.0 mm (JLCPCB's recommended height)
NAME = (1.4, 0.2)              # connector and block names
TITLE = (2.0, 0.3)
PAD_GAP = 0.25                 # print to pad copper

CONNECTORS = {'J1': 'RADAR PORT', 'D1': '5V OK', 'U1': '5 V REG'}
PIN_NAMES = {}
OPTIONAL = {'OPTIONAL: ID MEMORY': ('U4', 'C26')}
BLOCKS = [('AMPLIFIER', 21.0 * SC, 59.6 * SC), ('CONVERTER', 54.0 * SC, 39.6 * SC)]
PINS = {}


def short_value(ref, val):
    """The value as a beginner needs it beside the part."""
    v = val.split()
    if ref.startswith('R') and not ref.startswith('RV'):
        return v[0]
    if ref.startswith('C'):
        s = v[0].replace('uF', 'u').replace('nF', 'n').replace('pF', 'p')
        return s + (' C0G' if 'C0G' in val else '')
    if ref.startswith('F'):
        return v[0]
    if ref == 'D1':
        return 'YEL'
    if ref.startswith('U'):
        return {'L78M05': '78M05'}.get(val, val)
    return ''


def box(bb):
    return (TO(bb.GetLeft()) - OX, TO(bb.GetTop()) - OY, TO(bb.GetRight()) - OX, TO(bb.GetBottom()) - OY)


def hit(a, b, m=0.0):
    return a[0] < b[2] + m and b[0] < a[2] + m and a[1] < b[3] + m and b[1] < a[3] + m


DEBUG = os.environ.get("SILK_DEBUG", "")


def main(src, dst):
    b = pcbnew.LoadBoard(src)
    fps = {fp.GetReference(): fp for fp in b.GetFootprints()}
    pads, silk, court, fpsilk = [], [], {}, {}
    for ref, fp in fps.items():
        xs, ys = [], []
        for g in fp.GraphicalItems():
            if g.GetLayer() == pcbnew.F_SilkS:
                silk.append((ref, box(g.GetBoundingBox())))
                if g.GetClass() == 'PCB_SHAPE':
                    fpsilk.setdefault(ref, []).append((g, box(g.GetBoundingBox())))
            if g.GetLayer() == pcbnew.F_CrtYd:
                x1, y1, x2, y2 = box(g.GetBoundingBox()); xs += [x1, x2]; ys += [y1, y2]
        for p in fp.Pads():
            x1, y1, x2, y2 = box(p.GetBoundingBox())
            m = 1.6 if p.GetAttribute() == pcbnew.PAD_ATTRIB_NPTH and TO(p.GetDrillSize().x) > 2.0 else PAD_GAP
            pads.append((x1 - m, y1 - m, x2 + m, y2 + m))
            xs += [x1, x2]; ys += [y1, y2]
        court[ref] = (min(xs), min(ys), max(xs), max(ys))
        fp.Reference().SetVisible(False)
        fp.Value().SetVisible(False)
    # footprint print that would lie on another part's pad (for example the pin 1 arrow of a box header over a fuse): removed
    allpads = [(fp.GetReference(), box(p.GetBoundingBox())) for fp in b.GetFootprints() for p in fp.Pads()]
    drop = {}                                       # ref -> boxes of footprint print to remove
    for ref, items in fpsilk.items():
        for g, r in items:
            if any(o != ref and hit(r, q, 0.15) for o, q in allpads):
                drop.setdefault(ref, []).append(r)
    grow = True
    while grow:                                     # and the rest of the same drawing (for example the other sides of an arrow)
        grow = False
        for ref in list(drop):
            for g, r in fpsilk[ref]:
                if r not in drop[ref] and any(hit(r, d, 0.05) for d in drop[ref]) and r[2] - r[0] < 2.0 and r[3] - r[1] < 2.0:
                    drop[ref].append(r); grow = True
    for ref, boxes in drop.items():
        for g, r in fpsilk[ref]:
            if r in boxes:
                fps[ref].Remove(g)
        silk[:] = [x for x in silk if not (x[0] == ref and x[1] in boxes)]
    if drop:
        print('footprint print removed where it lay on another part\'s pad: %s' % sorted(drop))
    placed = []
    TEXT_GAP = [0.6]             # smallest gap between two texts (larger for the value lines)
    OWNER = [None]               # the part box of the label that is being placed (None: not a part label)

    def gap(r, q):
        dx = max(q[0] - r[2], r[0] - q[2], 0.0)
        dy = max(q[1] - r[3], r[1] - q[3], 0.0)
        return (dx * dx + dy * dy) ** 0.5

    def nearest_is_owner(r):
        """A part label must be nearer to its own part than to any other part (by at least 0.4 mm), so that a beginner
        cannot read it as the label of a neighbour. The module outline, the holes and the fiducials do not count."""
        own = gap(r, OWNER[0])
        for k, q in court.items():
            if hit(q, OWNER[0]) or k == 'A1' or k.startswith(('H', 'FID')):
                continue
            if gap(r, q) < own + 0.4:
                return False
        return True
    notes = []

    def free(r, why=False):
        if r[0] < XL + 0.6 or r[1] < 0.6 or r[2] > XR - 0.6 or r[3] > H - 0.6:
            return 'edge' if why else False
        if any(hit(r, p) for p in pads):
            return ('pad', [p for p in pads if hit(r, p)][:2]) if why else False
        if any(hit(r, s, 0.15) for _, s in silk):
            return ('silk', [q for q in silk if hit(r, q[1], 0.15)][:2]) if why else False
        if any(hit(r, q, -0.05) for k, q in court.items() if k != 'A1'):        # never under a part (between its pads)
            return ('part', [k for k, q in court.items() if k != 'A1' and hit(r, q, -0.05)][:2]) if why else False
        if OWNER[0] is not None and not nearest_is_owner(r):
            return 'nearer to another part' if why else False
        if why:
            return ('text', [o for o in placed if hit(r, o, TEXT_GAP[0])][:2])
        return not any(hit(r, o, TEXT_GAP[0]) for o in placed)

    def make(s, font, x, y, rot=0, layer=pcbnew.F_SilkS):
        t = pcbnew.PCB_TEXT(b)
        t.SetText(s); t.SetLayer(layer)
        t.SetTextSize(pcbnew.VECTOR2I(MM(font[0]), MM(font[0]))); t.SetTextThickness(MM(font[1]))
        t.SetHorizJustify(pcbnew.GR_TEXT_H_ALIGN_CENTER); t.SetVertJustify(pcbnew.GR_TEXT_V_ALIGN_CENTER)
        t.SetTextAngle(pcbnew.EDA_ANGLE(rot, pcbnew.DEGREES_T))
        t.SetMirrored(layer == pcbnew.B_SilkS)
        t.SetPosition(pcbnew.VECTOR2I(MM(OX + x), MM(OY + y)))
        return t

    def size(s, font):
        r = box(make(s, font, 50, 50).GetEffectiveTextShape().BBox())
        return r[2] - r[0], r[3] - r[1]

    def put(s, font, x, y, rot=0, force=False, layer=pcbnew.F_SilkS):
        t = make(s, font, x, y, rot, layer)
        r = box(t.GetEffectiveTextShape().BBox())
        if layer == pcbnew.F_SilkS and not force and not free(r):
            if DEBUG and s.startswith(DEBUG):
                print('DEBUG', s, [round(v, 2) for v in r], free(r, True))
            return None
        b.Add(t)
        if layer == pcbnew.F_SilkS:
            placed.append(r)
        return r

    def around(c, s, font, gaps=(0.25, 0.6, 1.0, 1.6), turn=True):
        """Put text s next to box c: right, left, above, below; upright first, then turned."""
        w, h = size(s, font)
        cx, cy = (c[0] + c[2]) / 2, (c[1] + c[3]) / 2
        for g in gaps:
            cand = [(c[2] + g + w / 2, cy, 0), (c[0] - g - w / 2, cy, 0), (cx, c[1] - g - h / 2, 0), (cx, c[3] + g + h / 2, 0),
                    (c[0] + w / 2, c[1] - g - h / 2, 0), (c[2] - w / 2, c[3] + g + h / 2, 0)]
            if turn:
                cand += [(c[2] + g + h / 2, y, 90) for y in (cy, cy + w / 4, cy - w / 4)] + [(c[0] - g - h / 2, y, 90) for y in (cy, cy + w / 4, cy - w / 4)]
            for x, y, rot in cand:
                OWNER[0] = c
                ok = put(s, font, x, y, rot)
                OWNER[0] = None
                if ok:
                    return True
        return False

    def leader(c, s):
        """Last resort: the reference a few millimetres away, with a thin line to the part."""
        import math
        w, hh = size(s, SMALL)
        cx, cy = (c[0] + c[2]) / 2, (c[1] + c[3]) / 2
        for d in (3.0, 4.0, 5.0, 6.5, 8.0, 10.0, 12.0, 14.0):
            for k in range(24):
                a = 2 * math.pi * k / 24
                x, y = cx + d * math.cos(a), cy + d * math.sin(a)
                r = (x - w / 2, y - hh / 2, x + w / 2, y + hh / 2)
                if not free(r):
                    continue
                # the line from the label's nearest edge point to the courtyard edge
                px, py = min(max(cx, r[0]), r[2]), min(max(cy, r[1]), r[3])
                qx, qy = min(max(px, c[0]), c[2]), min(max(py, c[1]), c[3])
                L = ((qx - px) ** 2 + (qy - py) ** 2) ** 0.5
                if L < 1.0:
                    continue
                px, py = px + (qx - px) * 0.35 / L, py + (qy - py) * 0.35 / L     # the line starts clear of its label
                nn = max(12, int(((qx - px) ** 2 + (qy - py) ** 2) ** 0.5 / 0.15))
                pts = [(px + (qx - px) * i / nn, py + (qy - py) * i / nn) for i in range(nn + 1)]
                if any(hit((u - 0.15, v - 0.15, u + 0.15, v + 0.15), q) for u, v in pts for q in pads):
                    continue
                if any(hit((u - 0.1, v - 0.1, u + 0.1, v + 0.1), q, 0.2) for u, v in pts[2:] for q in placed):
                    continue
                if any(hit((u - 0.1, v - 0.1, u + 0.1, v + 0.1), q, 0.2) for u, v in pts for _, q in silk):
                    continue                     # the line crosses no print of a part
                if any(hit((u - 0.05, v - 0.05, u + 0.05, v + 0.05), q) for u, v in pts for k, q in court.items()
                       if not hit(q, c) and k != 'A1'):
                    continue                     # and no other part: it points at its own part only
                put(s, SMALL, x, y)
                sh = pcbnew.PCB_SHAPE(b)
                sh.SetShape(pcbnew.SHAPE_T_SEGMENT); sh.SetStart(pcbnew.VECTOR2I(MM(OX + px), MM(OY + py)))
                sh.SetEnd(pcbnew.VECTOR2I(MM(OX + qx), MM(OY + qy))); sh.SetLayer(pcbnew.F_SilkS); sh.SetWidth(MM(0.12))
                b.Add(sh)
                placed.append((min(px, qx) - 0.06, min(py, qy) - 0.06, max(px, qx) + 0.06, max(py, qy) + 0.06))
                return True
        return False

    def line(x1, y1, x2, y2, layer=pcbnew.F_SilkS, w=0.15):
        sh = pcbnew.PCB_SHAPE(b)
        sh.SetShape(pcbnew.SHAPE_T_SEGMENT); sh.SetStart(pcbnew.VECTOR2I(MM(OX + x1), MM(OY + y1)))
        sh.SetEnd(pcbnew.VECTOR2I(MM(OX + x2), MM(OY + y2))); sh.SetLayer(layer); sh.SetWidth(MM(w))
        b.Add(sh)
        placed.append((min(x1, x2) - w, min(y1, y2) - w, max(x1, x2) + w, max(y1, y2) + w))

    def arrow2(x1, x2, y, layer=pcbnew.F_SilkS):
        """A double-headed arrow along x."""
        line(x1, y, x2, y, layer)
        for xe, d in ((x1, 1), (x2, -1)):
            line(xe, y, xe + d * 1.2, y - 0.7, layer); line(xe, y, xe + d * 1.2, y + 0.7, layer)

    # ---- fixed text first: title, block names
    def first_free(s, font, spots, layer=pcbnew.F_SilkS, rot=0):
        for x, y in spots:
            if put(s, font, x, y, rot, layer=layer):
                return True
        notes.append('no room for ' + s)
        return False
    first_free('FLOPSHOT K-LC2 RADAR', (1.2, 0.18), [(52.0 * SC, 30.0 * SC), (52.0 * SC, 29.4 * SC), (52.0 * SC, 31.0 * SC)])
    first_free('REV ' + REV + ' - NOT BUILT', SMALL, [(52.0 * SC, 31.9 * SC + 0.4), (52.0 * SC, 32.4 * SC + 0.4), (52.0 * SC, 33.0 * SC + 0.4)])
    for s, x, y in BLOCKS:
        first_free(s, NAME, [(x, y), (x, y - 0.6), (x + 2.0, y)])

    # ---- the radar module: what is up, and the beam axis (inside its outline: visible until the module is fitted)
    a1 = court['A1']
    mx = (a1[0] + a1[2]) / 2
    put('K-LC2: BACK COVER DOWN', SMALL, mx, a1[1] + 2.6, force=True)
    put('ANTENNA FACE LOOKS OUT', SMALL, mx, a1[1] + 4.4, force=True)
    put('80 DEG BEAM AXIS', NAME, mx, a1[1] + 9.4, force=True)
    arrow2(a1[0] + 3.0, a1[2] - 3.0, a1[1] + 11.4)
    put('KEEP THIS AXIS HORIZONTAL', SMALL, mx, a1[1] + 13.4, force=True)
    put('(34 DEG VERTICAL)', SMALL, mx, a1[1] + 15.2, force=True)
    for pad in fps['A1'].Pads():            # the name of each module pin, above the pin, inside the outline
        if pad.GetAttribute() != pcbnew.PAD_ATTRIB_PTH:
            continue
        c = box(pad.GetBoundingBox())
        nm = {'1': 'Q', '2': '5V', '3': 'I', '4': 'GND', '5': 'VCO'}[pad.GetNumber()]
        w, hh = size(nm, SMALL)
        put(nm, SMALL, (c[0] + c[2]) / 2, c[1] - 0.5 - w / 2, rot=90, force=True)

    # ---- optional section: a dashed box and a name
    dashes = []
    for name, refs in OPTIONAL.items():
        bx = [court[r] for r in refs if r in court]
        x1, y1 = min(q[0] for q in bx) - 0.8, min(q[1] for q in bx) - 0.8
        x2, y2 = max(q[2] for q in bx) + 0.8, max(q[3] for q in bx) + 0.8
        x1, y1, x2, y2 = max(x1, XL + 0.4), max(y1, 0.4), min(x2, XR - 0.4), min(y2, H - 0.4)
        for a, c in (((x1, y1), (x2, y1)), ((x2, y1), (x2, y2)), ((x2, y2), (x1, y2)), ((x1, y2), (x1, y1))):
            L = ((c[0] - a[0]) ** 2 + (c[1] - a[1]) ** 2) ** 0.5
            n = max(1, int(L / 1.6))
            for k in range(n):
                t0, t1 = k / n, min(1.0, k / n + 1.0 / L)
                p0 = (a[0] + (c[0] - a[0]) * t0, a[1] + (c[1] - a[1]) * t0)
                p1 = (a[0] + (c[0] - a[0]) * t1, a[1] + (c[1] - a[1]) * t1)
                seg = (min(p0[0], p1[0]) - 0.1, min(p0[1], p1[1]) - 0.1, max(p0[0], p1[0]) + 0.1, max(p0[1], p1[1]) + 0.1)
                if any(hit(seg, q) for q in pads) or any(hit(seg, q, 0.15) for _, q in silk) or any(hit(seg, q, 0.15) for q in placed):
                    continue
                dashes.append(seg)
                sh = pcbnew.PCB_SHAPE(b)
                sh.SetShape(pcbnew.SHAPE_T_SEGMENT); sh.SetStart(pcbnew.VECTOR2I(MM(OX + p0[0]), MM(OY + p0[1])))
                sh.SetEnd(pcbnew.VECTOR2I(MM(OX + p1[0]), MM(OY + p1[1]))); sh.SetLayer(pcbnew.F_SilkS); sh.SetWidth(MM(0.15))
                b.Add(sh)
        w, hh = size(name, SMALL)
        ok = False
        for (x, y) in ((x2 - w / 2 - 0.3, y2 + hh / 2 + 0.35), (x1 + w / 2 + 0.3, y2 + hh / 2 + 0.35), (x2 - w / 2 - 0.3, y1 - hh / 2 - 0.35),
                       (x1 + w / 2 + 0.3, y1 - hh / 2 - 0.35)):
            if put(name, SMALL, x, y):
                ok = True
                break
        if not ok:
            notes.append('no room for the name of ' + name)
    placed.extend(dashes)

    # ---- R14: what to fit (0 ohm; 68 ohm only with a 15 V charger)
    r14 = court['R14']
    rc = ((r14[0] + r14[2]) / 2, (r14[1] + r14[3]) / 2)
    near = sorted(((x / 10.0, y / 10.0) for y in range(20, int(H * 10) - 10, 4) for x in range(100, int(W * 10) - 100, 5)),
                  key=lambda p: (p[0] - rc[0]) ** 2 + (p[1] - rc[1]) ** 2)
    TEXT_GAP[0] = 1.0
    first_free('R14 OPTION: 68R 2W, 15 V CHARGER ONLY', SMALL, near[:4000])
    TEXT_GAP[0] = 0.6
    # ---- the port: pin 1 and the ribbon
    p1 = box([p for p in fps['J1'].Pads() if p.GetNumber() == '1'][0].GetBoundingBox())
    j1 = court['J1']
    first_free('PIN 1 = RIBBON STRIPE', SMALL, [((j1[0] + j1[2]) / 2, j1[1] - 0.95), ((j1[0] + j1[2]) / 2, j1[3] + 0.9), ((j1[0] + j1[2]) / 2, j1[3] + 1.4)])
    first_free('1', SMALL, [(j1[0] - 0.9, (p1[1] + p1[3]) / 2 - 1.6), (j1[0] - 0.9, (p1[1] + p1[3]) / 2 + 1.6), (p1[0] - 1.6, p1[1] - 1.4)])

    # ---- test points: their net names
    for ref, fp in sorted(fps.items()):
        if ref.startswith('TP'):
            p = fp.Pads()[0]
            n = p.GetNetname().lstrip('/') or 'NC'
            label = '%s %s' % (ref, n)
            c = box(p.GetBoundingBox())
            if not (around(c, label, SMALL, gaps=(0.25, 0.5, 0.9)) or around(c, ref, SMALL, gaps=(0.25, 0.5, 0.9)) or leader(c, ref)):
                notes.append('no room for test point name ' + ref)

    # ---- connector and lamp names
    for ref, s in CONNECTORS.items():
        if ref in court and not around(court[ref], s, NAME, gaps=(0.3, 0.8, 1.4)) and not around(court[ref], s, LABEL):
            notes.append('no room for the name ' + s)
    early = set()

    # ---- every other part: reference and value, or the reference alone
    full = refonly = none = 0
    FIRST = ('U1', 'U2', 'U3', 'U4', 'R11', 'R12', 'C7', 'C8', 'C9')
    todo = [r for r in sorted(fps, key=lambda r: (r not in FIRST, FIRST.index(r) if r in FIRST else 0, r[0], len(r), r))
            if not (r.startswith(('TP', 'H', 'FID')) or r in early)]
    full += len(early)
    vals = {r: short_value(r, fps[r].GetValue()) for r in todo}
    # pass 1: reference and value, upright, close to the part; pass 2: the same, turned or smaller; pass 3: reference alone
    rest = []
    for ref in todo:
        val, c = vals[ref], court[ref]
        if val and around(c, '%s %s' % (ref, val), LABEL, gaps=(0.25, 0.6, 1.0), turn=False):
            full += 1
        else:
            rest.append(ref)
    rest2 = []
    for ref in rest:
        val, c = vals[ref], court[ref]
        if val and (around(c, '%s %s' % (ref, val), LABEL) or around(c, '%s %s' % (ref, val), SMALL)):
            full += 1
        else:
            rest2.append(ref)
    for ref in rest2:
        val, c = vals[ref], court[ref]
        if val and leader(c, '%s %s' % (ref, val)):          # a leader line from the label to the part: no doubt which part
            full += 1
            notes.append('label with a leader line: %s %s' % (ref, val))
        elif around(c, ref, LABEL) or around(c, ref, SMALL) or around(c, ref, SMALL, gaps=(2.2, 3.0, 4.0)):
            refonly += 1
            if val:
                notes.append('value not printed: %s %s' % (ref, val))
        elif leader(c, ref):
            refonly += 1
            notes.append('reference with a leader line: %s' % ref)
        else:
            none += 1
            notes.append('nothing printed for ' + ref)

    # ---- back: what a person sees on the camera bar and when the ribbon goes on
    BL = pcbnew.B_SilkS
    put('K-LC2 RADAR BOARD REV ' + REV + ' - NOT BUILT', NAME, W / 2, H - 6.6, layer=BL)
    put('FOR THE TIMING + STROBE BOARD REV O: RADAR 1 (PRESENT FIRMWARE)', LABEL, W / 2, H - 4.6, layer=BL)
    put('RIBBON 150 MM MAX. METER CHECK OF ALL 14 WIRES: PIN N TO PIN N', LABEL, W / 2, H - 2.8, layer=BL)
    a1 = court['A1']
    mxb = (a1[0] + a1[2]) / 2                      # back print uses the same board coordinates (it is mirrored, not moved)
    put('BEHIND: K-LC2 MODULE', NAME, mxb, a1[1] + 4.0, layer=BL)
    put('80 DEG BEAM AXIS', NAME, mxb, a1[1] + 9.6, layer=BL)
    arrow2(a1[0] + 3.0, a1[2] - 3.0, a1[1] + 11.6, layer=BL)
    put('KEEP THIS AXIS HORIZONTAL', LABEL, mxb, a1[1] + 13.8, layer=BL)
    # port pin names: odd row beside its pins (left of the header), and the whole list in the free area
    NAMES = {1: '+15V_EXP', 2: 'GND', 3: 'GND', 4: 'NC (5V)', 5: '+3V3', 6: 'GND', 7: 'MCLK', 8: 'GND', 9: 'BCLK', 10: 'WS',
             11: 'DATA', 12: 'GND', 13: 'SDA', 14: 'SCL'}
    for pad in fps['J1'].Pads():
        n = int(pad.GetNumber())
        if n % 2 == 0:
            continue
        c = box(pad.GetBoundingBox())
        w, hh = size(NAMES[n], SMALL)
        put(NAMES[n], SMALL, c[0] - 0.5 - w / 2, (c[1] + c[3]) / 2, layer=BL)
    for i, s in enumerate(('RADAR PORT J1 (BOX HEADER, KEYED):', '1 +15V_EXP  2 GND  3 GND  4 NC (+5V)', '5 +3V3  6 GND  7 MCLK  8 GND',
                           '9 BCLK  10 WS  11 DATA  12 GND', '13 SDA  14 SCL (ONLY TO U4)')):
        put(s, LABEL, 47.0 * SC, 34.0 * SC + 2.0 * i, layer=BL)

    missing = {}
    for n in notes:
        if n.startswith('value not printed: '):
            ref, val = n[len('value not printed: '):].split(' ', 1)
            missing.setdefault(val, []).append(ref)
    spots = [(x / 10.0, y / 10.0) for y in range(20, int(H * 10) - 10, 4) for x in range(100, int(W * 10) - 100, 10)]
    for val, refs in sorted(missing.items(), key=lambda kv: -len(kv[1])):
        s = 'VALUES %s: %s' % (val, ' '.join(sorted(refs, key=lambda r: (r[0], int(r[1:])))))
        TEXT_GAP[0] = 1.2
        ok = any(put(s, SMALL, x, y) for x, y in spots)
        TEXT_GAP[0] = 0.6
        if ok:
            notes.append('value legend: ' + s)
        else:
            notes.append('no room for the value legend line ' + s)
    pcbnew.SaveBoard(dst, b)
    print('labels: %d with value, %d reference only, %d nothing' % (full, refonly, none))
    for n in notes:
        print('PRINT', n)


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])
