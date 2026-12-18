#!/usr/bin/env python3
"""Silkscreen for the routed rev O board (beginner assembly): each part's reference and value beside it, block names,
boxes round the optional sections, connector and pin names, polarity marks, test point names, and the controller pin
names. The rev N script (with the FlopShot artwork) is in archive/rev-N/generator/finish.py.
Usage: python3 finish.py <routed.kicad_pcb> <out.kicad_pcb>"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pcbnew
from outline import OX, OY, W, H, XL, XR, REV, YS

MM, TO = pcbnew.FromMM, pcbnew.ToMM
LABEL = (1.0, 0.15)            # reference and value: 1.0 mm (JLCPCB recommends 1.0 mm, 0.15 mm stroke)
SMALL = (1.0, 0.15)            # rev O fix of the review: no text under 1.0 mm (JLCPCB's recommended height)
NAME = (1.4, 0.2)              # connector and block names
TITLE = (2.0, 0.3)
PAD_GAP = 0.25                 # print to pad copper

CONNECTORS = {'J1': '15V USB-C PD IN', 'J4': 'CAM A', 'J5': 'CAM B', 'J7': 'CAM C', 'J8': 'CAM D', 'J14': 'RADAR 1',
              'J15': 'RADAR 2', 'J6': 'MIC SRC', 'J9': 'GAIN', 'J10': 'SAFE', 'J12': 'DEBUG', 'J13': 'SYNC',
              'D3': '15V OK', 'D5': 'ARMED', 'D8': 'IR ON', 'MK1': 'MIC', 'RV1': 'TRIGGER LEVEL'}
# what each header pin is, printed beside the pins on the front (rev O: a beginner reads the front)
PIN_NAMES = {'J10': {'1': 'ARM', '2': 'GND', '3': 'PARK'}, 'J12': {'1': '3V3', '2': '12', '3': '13', '4': '14', '5': 'G', '6': 'G'},
             'J13': {'1': 'OUT', '2': 'G', '3': 'NC', '4': 'NC'}, 'J6': {'1': '3V3', '2': 'SIG', '3': 'INT', '4': 'GND'},
             'J9': {'1': '23', '2': 'G', '3': '105'},
             'J4': {'1': 'TRIG', '3': 'STRB'}, 'J5': {'1': 'TRIG', '3': 'STRB'}, 'J7': {'1': 'TRIG', '3': 'STRB'}, 'J8': {'1': 'TRIG', '3': 'STRB'}}
OPTIONAL = {'OPTIONAL: CAM C': ('J7', 'R53', 'R57', 'R113', 'TP28', 'TP30'),
            'OPTIONAL: CAM D': ('J8', 'R55', 'R58', 'R114', 'TP29', 'TP31'),
            'OPTIONAL: RADAR 1': ('J14', 'F2', 'F3', 'F4', 'R61', 'R62', 'R63'),
            'OPTIONAL: RADAR 2': ('J15', 'F5', 'F6', 'F7', 'R45', 'R46', 'R47', 'R48', 'R64'),
            'OPTIONAL: SYNC': ('U15', 'C105', 'R107', 'J13')}
BLOCKS = [(n, x, y + YS) for n, x, y in (('MICROPHONE', 26.0, 13.2), ('MIC TRIGGER', 26.0, 34.6), ('FLASH LIMITER', 79.0, 49.4),
          ('GATE DRIVER', 76.0, 52.6), ('IR STROBE', 65.0, 106.7), ('15 V INPUT', 15.0, 76.6))]
PINS = {'J2': ['3V3', '3V3', 'RST', '4', '5', '6', '7', '15', '16', '17', '18', '8', '3', '46', '9', '10', '11', '12', '13', '14', '5V', 'G'],
        'J3': ['G', 'TX', 'RX', '1', '2', '42', '41', '40', '39', '38', '37', '36', '35', '0', '45', '48', '47', '21', '20', '19', 'G', 'G']}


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
    if ref in ('D1', 'D4'):
        return 'SS34'
    if ref == 'D2':
        return 'SMAJ20A'
    if ref in ('D6', 'D7'):
        return val
    if ref in ('D3', 'D5', 'D8'):
        return {'Yellow': 'YEL', 'Red': 'RED'}.get(val, val)
    if ref.startswith('U'):
        return {'SN74LV123A': 'LV123A', '74LVC1G10': '1G10', '74LVC1G02': '1G02', '74AHCT1G125': '1G125'}.get(val, val)
    if ref == 'Q1':
        return 'AOD4184A'
    if ref == 'RV1':
        return '20k'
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
    notes = []

    def free(r, why=False):
        if r[0] < XL + 0.6 or r[1] < 0.6 or r[2] > XR - 0.6 or r[3] > H - 0.6:
            return 'edge' if why else False
        if any(hit(r, p) for p in pads):
            return ('pad', [p for p in pads if hit(r, p)][:2]) if why else False
        if any(hit(r, s, 0.15) for _, s in silk):
            return ('silk', [q for q in silk if hit(r, q[1], 0.15)][:2]) if why else False
        if why:
            return ('text', [o for o in placed if hit(r, o, 0.25)][:2])
        return not any(hit(r, o, 0.25) for o in placed)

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
                if put(s, font, x, y, rot):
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
                put(s, SMALL, x, y)
                sh = pcbnew.PCB_SHAPE(b)
                sh.SetShape(pcbnew.SHAPE_T_SEGMENT); sh.SetStart(pcbnew.VECTOR2I(MM(OX + px), MM(OY + py)))
                sh.SetEnd(pcbnew.VECTOR2I(MM(OX + qx), MM(OY + qy))); sh.SetLayer(pcbnew.F_SilkS); sh.SetWidth(MM(0.12))
                b.Add(sh)
                placed.append((min(px, qx) - 0.06, min(py, qy) - 0.06, max(px, qx) + 0.06, max(py, qy) + 0.06))
                return True
        return False

    # ---- fixed text first: title, caution, block names
    put('FLOPSHOT  TIMING + STROBE  REV ' + REV, (1.6, 0.25), 33.0, 3.0, force=True)
    put('NOT BUILT - DESIGN ONLY', SMALL, 33.0, 5.6, force=True)
    put('ASSEMBLY: hardware/docs/assembly-guide-rev-O.md', SMALL, 33.0, 7.4, force=True)
    for s, x, y in BLOCKS:
        if not put(s, NAME, x, y):
            notes.append('no room for block name ' + s)
    for i, s in enumerate(('INVISIBLE IR: DO NOT STARE, USE A CAMERA',)):
        if not put(s, SMALL, 65.0, H - 1.3):
            notes.append('no room for the IR caution line ' + s)

    # ---- optional sections: a box and a name
    dashes = []
    for name, refs in OPTIONAL.items():
        bx = [court[r] for r in refs if r in court]
        x1, y1 = min(q[0] for q in bx) - 0.8, min(q[1] for q in bx) - 0.8
        x2, y2 = max(q[2] for q in bx) + 0.8, max(q[3] for q in bx) + 0.8
        x1, y1, x2, y2 = max(x1, XL + 0.4), max(y1, 0.4), min(x2, XR - 0.4), min(y2, H - 0.4)
        for a, c in (((x1, y1), (x2, y1)), ((x2, y1), (x2, y2)), ((x2, y2), (x1, y2)), ((x1, y2), (x1, y1))):
            L = ((c[0] - a[0]) ** 2 + (c[1] - a[1]) ** 2) ** 0.5
            n = max(1, int(L / 1.6))
            for k in range(n):                       # a dashed line: 1.0 mm dashes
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
        for (x, y) in ((x1 + w / 2 + 0.3, y1 - hh / 2 - 0.35), (x1 + w / 2 + 0.3, y2 + hh / 2 + 0.35), (x2 - w / 2 - 0.3, y1 - hh / 2 - 0.35),
                       (x2 - w / 2 - 0.3, y2 + hh / 2 + 0.35), (x1 + w / 2 + 0.4, y1 + hh / 2 + 0.4), (x2 - w / 2 - 0.4, y2 - hh / 2 - 0.4)):
            if y - hh / 2 < 1.2:                        # not at the board edge
                continue
            if put(name, SMALL, x, y):
                ok = True
                break
        if not ok:
            for (x, y) in ((x2 + hh / 2 + 0.35, (y1 + y2) / 2), (x1 - hh / 2 - 0.35, (y1 + y2) / 2)):
                if put(name, SMALL, x, y, rot=90):
                    ok = True
                    break
        if not ok:
            notes.append('no room for the name of ' + name)

    placed.extend(dashes)

    # ---- controller pin names between the socket rows (inner row names above its pins, outer row names below its pins)
    for ref, names in PINS.items():
        for pad in fps[ref].Pads():
            x1, y1, x2, y2 = box(pad.GetBoundingBox())
            nm = names[int(pad.GetNumber()) - 1]
            cy = (y1 + y2) / 2
            ok = any(put(nm, SMALL, (x1 + x2) / 2, cy + d * (-1 if ref == 'J2' else 1)) for d in (2.3, 2.7, 3.1))
            if not ok and not any(put(nm, SMALL, (x1 + x2) / 2, cy + d * (1 if ref == 'J2' else -1)) for d in (2.3, 2.7)):
                notes.append('no room for controller pin name %s %s' % (ref, nm))
    xs = sorted(TO(p.GetPosition().x) - OX for p in fps['J2'].Pads())
    put('ESP32-S3 BOARD, DEVKITC-1 PIN ORDER', LABEL, (xs[0] + xs[-1]) / 2, 30.4 + YS) or notes.append('no room for the controller title')
    put('ROWS 25.4 MM APART (N16R8 MODULE)', LABEL, (xs[0] + xs[-1]) / 2, 32.2 + YS) or notes.append('no room for the row note')
    any(put('J3', LABEL, x, 20.0 + YS + dy) for x in (xs[0] - 3.0, xs[-1] + 2.3) for dy in (0.0, -2.0, 2.0)) or notes.append('no room for J3')
    put('J2', LABEL, xs[0] - 3.0, 45.4 + YS) or put('J2', LABEL, xs[-1] + 2.3, 45.4 + YS) or notes.append('no room for J2')
    put('< ANTENNA END', SMALL, xs[0] + 6.0, 27.6 + YS) or notes.append('no room for ANTENNA END')
    put('USB END >', SMALL, xs[-1] - 4.0, 27.6 + YS) or notes.append('no room for USB END')

    for ref in ('J4', 'J5', 'J7', 'J8'):
        if not around(court[ref], CONNECTORS[ref], NAME, gaps=(0.3, 0.8, 1.4)):
            notes.append('no room for the name ' + CONNECTORS[ref])
    # ---- rev O fix of the review: the parts that the guide names, and the timing parts, get their labels first
    early = set()
    for ref in ('Q1', 'R33', 'C30', 'R35', 'C34', 'C103', 'R112', 'R114', 'R58', 'R36', 'R46', 'R47', 'R48', 'F5', 'U15', 'R54', 'R21', 'R37', 'R38'):
        val = short_value(ref, fps[ref].GetValue())
        c = court[ref]
        if ref == 'Q1':          # fix of the review: the label beside the body, joined to it, not in the row of other labels
            ok = leader(c, '%s %s' % (ref, val)) or around(c, '%s %s' % (ref, val), LABEL)
        else:                    # the value matters most on the timing parts: a leader line before the reference alone
            short = val.replace(' C0G', '')
            ok = (around(c, '%s %s' % (ref, val), LABEL, gaps=(0.25, 0.6, 1.0), turn=True) or leader(c, '%s %s' % (ref, val))
                  or (short != val and (around(c, '%s %s' % (ref, short), LABEL, gaps=(0.25, 0.6, 1.0), turn=True)
                                        or leader(c, '%s %s' % (ref, short))))
                  or around(c, ref, LABEL, gaps=(0.25, 0.6, 1.0)) or leader(c, ref))
        if ok:
            early.add(ref)

    for ref in ('TP12', 'TP22', 'TP28', 'TP29', 'TP13', 'TP14', 'TP30', 'TP31'):
        c = box(fps[ref].Pads()[0].GetBoundingBox())
        around(c, ref, LABEL, gaps=(0.25, 0.5, 0.9)) or leader(c, ref) or notes.append('no room for test point name ' + ref)

    # ---- connector names and header pin names
    for ref, s in CONNECTORS.items():
        if ref in ('J4', 'J5', 'J7', 'J8'):
            continue
        if ref in court and not around(court[ref], s, NAME, gaps=(0.3, 0.8, 1.4)) and not around(court[ref], s, LABEL):
            notes.append('no room for the name ' + s)
    for ref, names in PIN_NAMES.items():
        ps = [p for p in fps[ref].Pads() if p.GetNumber()]
        xs = [TO(p.GetPosition().x) for p in ps]
        across = max(xs) - min(xs) > 1.0                  # a row along x: names turned, above or below the pins
        for pad in ps:
            if pad.GetNumber() not in names:
                continue
            c = box(pad.GetBoundingBox())
            nm = names[pad.GetNumber()]
            w, hh = size(nm, SMALL)
            cx, cy = (c[0] + c[2]) / 2, (c[1] + c[3]) / 2
            if across:
                cand = [(cx, c[3] + 0.3 + w / 2 + g, 90) for g in (0.0, 0.4, 0.9, 2.5, 3.3)] + [(cx, c[1] - 0.3 - w / 2 - g, 90) for g in (0.0, 0.4, 0.9, 2.5, 3.3)]
            else:
                cand = [(c[2] + 0.3 + w / 2 + g, cy, 0) for g in (0.0, 0.4, 0.9)] + [(c[0] - 0.3 - w / 2 - g, cy, 0) for g in (0.0, 0.4, 0.9)]
            if not any(put(nm, SMALL, x, y, rot) for x, y, rot in cand):
                notes.append('no room for pin name %s %s' % (ref, pad.GetNumber()))
    for ref in ('J14', 'J15'):                         # pin 1 of the radar ports
        c = box([p for p in fps[ref].Pads() if p.GetNumber() == '1'][0].GetBoundingBox())
        around(c, '1', SMALL, gaps=(0.3, 0.6), turn=False)

    # (the emitter footprint carries its own cathode bar: no extra print)

    # ---- test points: their net names
    ROW = ('TP7', 'TP10', 'TP8', 'TP9', 'TP11', 'TP27')       # the limiter test point row: numbers, above and below in turn
    for i, ref in enumerate(ROW):
        c = box(fps[ref].Pads()[0].GetBoundingBox())
        w, hh = size(ref, LABEL)
        cx = (c[0] + c[2]) / 2
        ys = [c[3] + 0.5 + hh / 2, c[1] - 0.5 - hh / 2]
        if i % 2:
            ys.reverse()
        if not any(put(ref, LABEL, cx, y) for y in ys + [y + d for y in ys for d in (0.5, -0.5)]):
            notes.append('no room for test point number ' + ref)
    for ref, fp in sorted(fps.items()):
        if ref.startswith('TP') and ref not in ROW and ref not in ('TP12', 'TP22', 'TP28', 'TP29', 'TP13', 'TP14', 'TP30', 'TP31'):
            p = fp.Pads()[0]
            n = p.GetNetname().lstrip('/') or 'NC'
            label = '%s %s' % (ref, 'GND' if n == 'GND' else n)       # rev O fix: the number that the guide uses, and the net
            c = box(p.GetBoundingBox())
            if not (around(c, label, SMALL, gaps=(0.25, 0.5, 0.9)) or around(c, ref, SMALL, gaps=(0.25, 0.5, 0.9))
                    or leader(c, ref)):
                notes.append('no room for test point name ' + ref)

    # ---- every other part: reference and value, or the reference alone
    full = refonly = none = 0
    FIRST = ('R33', 'C30', 'R35', 'C34', 'Q1', 'U1', 'U2', 'U3', 'U4', 'U15', 'R46', 'R47', 'F5', 'R114', 'R54', 'R21', 'R63', 'R64')
    todo = [r for r in sorted(fps, key=lambda r: (r not in FIRST, FIRST.index(r) if r in FIRST else 0, r[0], len(r), r))
            if not (r.startswith(('TP', 'H', 'FID')) or r in ('J2', 'J3') or r in early)]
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
        if around(c, ref, LABEL) or around(c, ref, SMALL) or around(c, '%s %s' % (ref, val) if val else ref, SMALL, gaps=(2.2, 3.0)) or around(c, ref, SMALL, gaps=(2.2, 3.0, 4.0)):
            refonly += 1
            if val:
                notes.append('value not printed: %s %s' % (ref, val))
        elif leader(c, ref):
            refonly += 1
            notes.append('reference with a leader line: %s' % ref)
        else:
            none += 1
            notes.append('nothing printed for ' + ref)

    # ---- back: the camera connector pinout and the radar port pinout, as a reminder
    for i, s in enumerate(('CAMERA PORTS: 1 TRIG+  2 GND  3 STROBE+  4 GND',
                           'RADAR PORTS: 1 +15V_EXP 2 GND 3 +5V 4 GND 5 +3V3 6 GND 7 MCLK 8 GND',
                           '9 BCLK 10 WS 11 DATA 12 GND 13 SDA 14 SCL',
                           'TIMING + STROBE REV ' + REV + ' - TWO LAYERS - NOT BUILT')):
        put(s, LABEL, W / 2, 60.0 + 2.0 * i, layer=pcbnew.B_SilkS)

    pcbnew.SaveBoard(dst, b)
    print('labels: %d with value, %d reference only, %d nothing' % (full, refonly, none))
    for n in notes:
        print('PRINT', n)


def pinx_mid(fps):
    pads = list(fps['J2'].Pads())
    xs = [TO(p.GetPosition().x) - OX for p in pads]
    return (min(xs) + max(xs)) / 2


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])
