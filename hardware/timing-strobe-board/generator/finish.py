#!/usr/bin/env python3
"""Silkscreen for the routed board: FlopShot artwork on both sides, connector and pin legends,
test point names, and each reference moved to a free spot beside its part (or hidden if there is none).
Usage: python3 finish.py <routed.kicad_pcb> <out.kicad_pcb>"""
import sys
import pcbnew
from shapely.geometry import box as sbox, Point, LineString
from shapely.ops import unary_union
from shapely.strtree import STRtree
import brand

OX, OY, W, H = 100.0, 100.0, 100.0, 99.0
XL, XR = 0.55, 99.55
MM, TO = pcbnew.FromMM, pcbnew.ToMM
REF_SIZES = ((1.0, 0.15), (0.8, 0.15))      # JLCPCB: 1.0 mm recommended, 0.8 mm smallest; stroke at least 0.15 mm
NAME, TITLE = (1.3, 0.2), (1.0, 0.15)
PAD_GAP = 0.2                                # silkscreen to solder mask opening
CONNECTORS = {'J4': 'CAM A', 'J5': 'CAM B', 'J1': 'USB-C PD 15V', 'J6': 'MIC SRC', 'MK1': 'MIC', 'D3': '15V OK',
              'A1': 'K-LC2', 'J10': 'SAFE', 'J12': 'DEBUG', 'J13': 'SYNC', 'D5': 'ARMED', 'D8': 'IR ON'}
# headers: what each pin is, printed on the back beside the pins. (names, side of the pins the names go on)
BACK_PINS = {'J10': ({'1': 'ARM', '2': 'GND', '3': 'PARK'}, 'below'),
             'J12': ({'1': '3V3', '2': 'IO12', '3': 'IO13', '4': 'IO14', '5': 'GND', '6': 'GND'}, 'below-side'),
             'J13': ({'1': 'OUT', '2': 'GND', '3': 'NC', '4': 'NC'}, 'below')}
POWER_IN = 'USB-C PD 15V'                    # printed above the receptacle on the front and behind it on the back
GAIN = ('23', '105')                         # microphone gain with a shunt on J9 pins 1-2, on pins 2-3 (none: 5)
REV = 'REV N'
# controller board pins, socket pin 1 at the antenna end. J2 is the inner row, J3 the row at the top edge.
PINS = {'J2': ['3V3', '3V3', 'RST', 'IO4', 'IO5', 'IO6', 'IO7', 'IO15', 'IO16', 'IO17', 'IO18', 'IO8', 'IO3', 'IO46', 'IO9', 'IO10',
               'IO11', 'IO12', 'IO13', 'IO14', '5V', 'GND'],
        'J3': ['GND', 'TX', 'RX', 'IO1', 'IO2', 'IO42', 'IO41', 'IO40', 'IO39', 'IO38', 'IO37', 'IO36', 'IO35', 'IO0', 'IO45', 'IO48',
               'IO47', 'IO21', 'IO20', 'IO19', 'GND', 'GND']}
NAME_FIRST = {'J12': (79.4, 33.6)}            # the DEBUG name: left of pin 1, above the logo
NAME_SPOTS = {'J1': [(92.8, 49.25, 0), (92.8, 49.1, 0)], 'J12': [(88.6, 35.5, 0), (86.0, 35.5, 0)], 'D5': [(91.1, 39.1, 90), (91.0, 39.1, 90), (91.2, 39.1, 90)]}
MODULE = (42.7, 1.2, 99.1, 29.2)             # outline of the controller board on its sockets; its antenna end reaches 5.8 mm further left
LOGO_F = (72.4, 41.5, 16.0)                  # front artwork: left, bottom, width (rev L: between the microphone and camera A; the old place went with the 7 mm)
LOGO_B = (20.0, 93.0, 54.0)                  # back artwork, board coordinates
# rows of like parts: label them all the same way, even if a letter then lands on a via
MIRRORED = ('J4', 'J5')                      # camera connectors: left one first
TP_ROWS = (['TP7', 'TP10', 'TP8', 'TP9', 'TP11', 'TP27'],)     # rev N: in the order of their crossings of the socket row
COVERED = ()                                # rev N: TP17 (+15 V beside ARM) is removed from the design; measure 15 V at D2 or C1
TOOLING_MASK = 0.148                         # rev N: JLCPCB asks for this solder mask expansion round a 1.152 mm tooling hole.
                                             # KiCad ignores a mask margin on a pad that is on no copper layer, so the pad itself is made larger.
ROWS = ['D%d' % i for i in range(10, 22)] + ['R1%d' % i for i in range(6)] + ['C5', 'C6', 'C7', 'C8']


def box(bb):
    return (TO(bb.GetLeft()) - OX, TO(bb.GetTop()) - OY, TO(bb.GetRight()) - OX, TO(bb.GetBottom()) - OY)


def ink_box(t):
    """What a text really prints, tighter than KiCad's selection box."""
    return box(t.GetEffectiveTextShape().BBox())


def hit(a, b, m=0.0):
    return a[0] < b[2] + m and b[0] < a[2] + m and a[1] < b[3] + m and b[1] < a[3] + m


def netname(p):
    n = p.GetNetname()
    if not n or n.startswith('unconnected'):
        return 'NC'
    return n.lstrip('/')


def main(src, dst):
    b = pcbnew.LoadBoard(src)
    fps = {fp.GetReference(): fp for fp in b.GetFootprints()}
    for ref in COVERED:                      # no mask opening and no paste: the pad stays as copper under the mask
        for pad in fps[ref].Pads():
            ls = pcbnew.LSET(); ls.AddLayer(pcbnew.F_Cu); pad.SetLayerSet(ls)
    for ref, fp in fps.items():
        if ref.startswith('TH'):
            for pad in fp.Pads():
                d = pad.GetDrillSize().x + 2 * MM(TOOLING_MASK)
                pad.SetLocalSolderMaskMargin(0); pad.SetSize(pcbnew.VECTOR2I(d, d))
    obst = {'F': [], 'B': []}            # (owner, box): pads, courtyards, footprint silk
    court = {}
    for ref, fp in fps.items():
        side = 'B' if fp.IsFlipped() else 'F'
        lay = pcbnew.B_CrtYd if side == 'B' else pcbnew.F_CrtYd
        xs, ys = [], []
        for g in fp.GraphicalItems():
            if g.GetLayer() in (lay, pcbnew.B_SilkS if side == 'B' else pcbnew.F_SilkS):
                x1, y1, x2, y2 = box(g.GetBoundingBox())
                xs += [x1, x2]; ys += [y1, y2]
        for p in fp.Pads():
            x1, y1, x2, y2 = box(p.GetBoundingBox())
            xs += [x1, x2]; ys += [y1, y2]
            through = p.GetAttribute() in (pcbnew.PAD_ATTRIB_PTH, pcbnew.PAD_ATTRIB_NPTH)
            m = PAD_GAP
            if p.GetAttribute() == pcbnew.PAD_ATTRIB_NPTH:      # screw head room, or a little for a peg or sound hole
                m = 1.6 if TO(p.GetDrillSize().x) > 2.0 else 0.5
            for s in (('F', 'B') if through else (side,)):
                obst[s].append((ref + ':pad', (x1 - m, y1 - m, x2 + m, y2 + m)))
        c = (min(xs), min(ys), max(xs), max(ys))
        court[ref] = (side, c)
        obst[side].append((ref, c))
    vias = [t for t in b.GetTracks() if t.GetClass() == 'PCB_VIA']
    vbox = [(TO(v.GetPosition().x) - OX - 0.4, TO(v.GetPosition().y) - OY - 0.4,
             TO(v.GetPosition().x) - OX + 0.4, TO(v.GetPosition().y) - OY + 0.4) for v in vias]
    placed = {'F': [], 'B': []}          # boxes of everything already printed
    ink = {'F': [], 'B': []}             # the same as shapes, for the via clean-up and the audit
    hidden, notes, legend = [], [], []

    def free(side, r, own, dodge_vias):
        if r[0] < XL + 0.7 or r[1] < 0.7 or r[2] > XR - 0.7 or r[3] > H - 0.7:
            return False
        for ref, o in obst[side]:
            if ref == own:                 # a label may sit inside its own courtyard, never on a pad
                continue
            if hit(r, o, 0.1):
                return False
        if any(hit(r, o, 0.2) for o in placed[side]):
            return False
        return not (dodge_vias and any(hit(r, o) for o in vbox))

    def reserve(side, r, shape=None):
        placed[side].append(r)
        ink[side].append(shape if shape is not None else sbox(*r))

    def style(t, side, size, thick):
        t.SetTextSize(pcbnew.VECTOR2I(MM(size), MM(size))); t.SetTextThickness(MM(thick))
        t.SetLayer(pcbnew.B_SilkS if side == 'B' else pcbnew.F_SilkS)
        t.SetHorizJustify(pcbnew.GR_TEXT_H_ALIGN_CENTER); t.SetVertJustify(pcbnew.GR_TEXT_V_ALIGN_CENTER)
        t.SetMirrored(side == 'B')

    def measure(s, size, thick):
        t = pcbnew.PCB_TEXT(b)
        t.SetText(s); style(t, 'F', size, thick)
        t.SetPosition(pcbnew.VECTOR2I(MM(OX + 50), MM(OY + 35)))
        r = ink_box(t)
        return r[2] - r[0], r[3] - r[1]

    def add_text(s, side, x, y, rot=0, font=TITLE, anchor='c'):
        """Board text. anchor: c centre, l/r left or right edge at x (board coordinates), t/b top or bottom edge at y."""
        t = pcbnew.PCB_TEXT(b)
        t.SetText(s); style(t, side, *font)
        t.SetTextAngle(pcbnew.EDA_ANGLE(rot, pcbnew.DEGREES_T))
        t.SetPosition(pcbnew.VECTOR2I(MM(OX + x), MM(OY + y)))
        r = ink_box(t)
        dx = {'l': x - r[0], 'r': x - r[2]}.get(anchor, 0.0)
        dy = {'t': y - r[1], 'b': y - r[3]}.get(anchor, 0.0)
        if dx or dy:
            t.SetPosition(pcbnew.VECTOR2I(MM(OX + x + dx), MM(OY + y + dy)))
            r = (r[0] + dx, r[1] + dy, r[2] + dx, r[3] + dy)
        b.Add(t)
        reserve(side, r)
        return r

    def add_art(g, side, x, ybot, mirror=False):
        """Polygon artwork with its bottom-left corner at (x, ybot) in board coordinates."""
        gb = g.bounds
        brand.put(b, g, x, ybot, pcbnew.B_SilkS if side == 'B' else pcbnew.F_SilkS, mirror, OX, OY)
        from shapely import affinity
        s = affinity.scale(g, -1 if mirror else 1, -1, origin=(0, 0))
        sb = s.bounds
        s = affinity.translate(s, x - sb[0], ybot - sb[3])
        reserve(side, (x, ybot - (gb[3] - gb[1]), x + gb[2] - gb[0], ybot), s)
        return s

    def spot(side, c, w, h, own, turn=True, dodges=(True, False), first=None, only=False):
        """A free place for a w x h label around box c: nearest first, upright before turned, clear of vias if possible."""
        cx, cy = (c[0] + c[2]) / 2, (c[1] + c[3]) / 2
        for dodge in dodges:
            for g in (0.3, 0.6, 1.0, 1.6, 2.3):
                cand = list(first(g)) if first else []
                if only:
                    turn = False
                for x in (() if only else (cx, c[0] + w / 2, c[2] - w / 2)):
                    cand += [(x, c[1] - h / 2 - g, 0), (x, c[3] + h / 2 + g, 0)]
                for y in (() if only else (cy, c[1] + h / 2, c[3] - h / 2)):
                    cand += [(c[2] + w / 2 + g, y, 0), (c[0] - w / 2 - g, y, 0)]
                if turn:
                    for y in (cy, c[1] + w / 2, c[3] - w / 2):
                        cand += [(c[2] + h / 2 + g, y, 90), (c[0] - h / 2 - g, y, 90)]
                if not only:
                    cand += [(cx, c[1] - w / 2 - g, 90), (cx, c[3] + w / 2 + g, 90)]
                for x, y, rot in cand:
                    r = (x - w / 2, y - h / 2, x + w / 2, y + h / 2) if rot == 0 else (x - h / 2, y - w / 2, x + h / 2, y + w / 2)
                    if free(side, r, own, dodge):
                        return x, y, rot
        return None

    # ---- front artwork and fixed notes -------------------------------------------------------
    if LOGO_F:
        add_art(brand.lockup(LOGO_F[2], 0.2), 'F', LOGO_F[0], LOGO_F[1])
        add_text('TIMING+STROBE  ' + REV, 'F', LOGO_F[0] + LOGO_F[2] / 2, LOGO_F[1] + 1.4, font=TITLE)     # short: the first string resistor is 33.4 mm from the left edge
    add_art(brand.warning(2.9), 'F', 13.4, 85.3)         # caution beside the emitters, on their left
    for i, s in enumerate(('INVISIBLE IR', '850 nm', 'DO NOT STARE')):
        add_text(s, 'F', 17.2, 81.0 + 1.75 * i, font=TITLE, anchor='l')
    r = measure('IR STROBE', *NAME)
    for ty in (H - 2.6, H - 2.3, H - 2.0, H - 1.8, H - 1.6):
        if free('F', (50 - r[0] / 2, ty - r[1] / 2, 50 + r[0] / 2, ty + r[1] / 2), '', False):
            add_text('IR STROBE', 'F', 50.0, ty, font=NAME)
            break
    else:
        notes.append('no room for the IR STROBE title')

    # ---- controller board: pin names between the socket rows, both sides; what each pin does, on the back --------
    for side in ('F', 'B'):
        for ref, names in PINS.items():
            for pad in fps[ref].Pads():
                x1, y1, x2, y2 = box(pad.GetBoundingBox())
                x = (x1 + x2) / 2
                name = names[int(pad.GetNumber()) - 1]
                inner = (y1 + y2) / 2 > 15           # the inner row: its names go above the pads, the outer row's below
                if side == 'F' and inner:          # rev N: two resistors stand between the pin names here: a name moves a little sideways if it would print on a pad
                    w, h = measure(name, *TITLE)
                    for dx in (0.0, 0.15, -0.15, 0.3, -0.3, 0.45, -0.45):
                        q = (x + dx - h / 2 - 0.12, y1 - 1.0 - w - 0.1, x + dx + h / 2 + 0.12, y1 - 1.0)
                        if not any(o[0] < q[2] and q[0] < o[2] and o[1] < q[3] and q[1] < o[3] for oref, o in obst['F'] if oref.endswith(':pad')):
                            x += dx
                            break
                r = add_text(name, side, x, (y1 - 1.0) if inner else (y2 + 1.0), rot=90, anchor='b' if inner else 't')
                if side == 'B' and inner and netname(pad) not in ('NC', 'GND', '+3V3', '+5V'):
                    add_text(netname(pad), side, x, r[1] - 0.7, rot=90, font=(0.9, 0.15), anchor='b')
        if side == 'B':
            add_text('ESP32-S3 BOARD  (DEVKITC-1 PIN ORDER, 25.4 mm ROWS)', side, 69.0, 12.2, font=TITLE)
        else:                                  # rev M: the flash limiter is under the controller board on the front
            add_text('ESP32-S3 BOARD', side, 58.5, 12.2, font=TITLE)
        add_text('ANTENNA END', side, 46.0, 9.2, font=TITLE, anchor='l')
        add_text('USB END', side, 97.0, 9.2, font=TITLE, anchor='r')

    # ---- microphone gain header: what each shunt position gives, on both sides ---------------------
    gp = {p.GetNumber(): box(p.GetBoundingBox()) for p in fps['J9'].Pads()}
    gx = {n: (r[0] + r[2]) / 2 for n, r in gp.items()}
    gy = min(r[1] for r in gp.values())          # top edge of the pads
    for side in ('F', 'B'):
        add_text(GAIN[0], side, (gx['1'] + gx['2']) / 2, gy - 1.65, font=(0.9, 0.15))
        add_text(GAIN[1], side, (gx['2'] + gx['3']) / 2, gy - 1.65, font=(0.9, 0.15))
        add_text('GAIN x', side, gx['2'], gy - 3.1, font=TITLE)

    # ---- microphone source header (rev L): a shunt on pins 2-3 selects the onboard microphone ------
    sp = {p.GetNumber(): box(p.GetBoundingBox()) for p in fps['J6'].Pads()}
    add_text('INT', 'F', max(r[2] for r in sp.values()) + 1.5, (sp['2'][1] + sp['2'][3] + sp['3'][1] + sp['3'][3]) / 4, rot=90, font=(0.9, 0.15))   # rev M: on the inner side, the header is 2 mm from the board edge

    # ---- SAFE header (rev N): show on the front which shunt position is safe -----------------------
    jp = {p.GetNumber(): box(p.GetBoundingBox()) for p in fps['J10'].Pads()}
    jx = {n: (r[0] + r[2]) / 2 for n, r in jp.items()}
    jy0, jy1 = min(r[1] for r in jp.values()), max(r[3] for r in jp.values())
    ul = pcbnew.PCB_SHAPE(b); ul.SetShape(pcbnew.SHAPE_T_SEGMENT)          # a bar under pins 1 and 2: the SAFE position
    ul.SetStart(pcbnew.VECTOR2I(MM(OX + jx['1'] - 0.9), MM(OY + jy1 + 0.95))); ul.SetEnd(pcbnew.VECTOR2I(MM(OX + jx['2'] + 0.9), MM(OY + jy1 + 0.95)))
    ul.SetLayer(pcbnew.F_SilkS); ul.SetWidth(MM(0.2)); b.Add(ul)
    reserve('F', (jx['1'] - 1.0, jy1 + 0.8, jx['2'] + 1.0, jy1 + 1.1))
    add_text('SAFE', 'F', (jx['1'] + jx['2']) / 2, jy1 + 1.4, font=NAME, anchor='t')
    add_text('PARK', 'F', jx['3'], jy0 - 0.95, font=(0.9, 0.15), anchor='b')

    # ---- test point names, then references --------------------------------------------------------
    order = sorted(fps.values(), key=lambda f: (0 if any(f.GetReference() in r for r in TP_ROWS) else 1 if f.GetReference().startswith('TP')
                                                else 2 if f.GetReference()[0] in 'UJQD' else 3,
                                                len(f.GetReference()), f.GetReference()))
    def label(fp):
        ref = fp.GetReference()
        side, c = court[ref]
        t = fp.Reference()
        if ref.startswith('H'):
            t.SetVisible(False)
            return
        if ref.startswith('TP'):
            t.SetVisible(False)
            if ref in COVERED:
                return
            name = fp.GetValue()
            row = next((r for r in TP_ROWS if ref in r), None)
            done = False
            for label in (name, ref):
                for font in REF_SIZES:
                    w, h = measure(label, *font)
                    if row:          # test points in a row: a label must point at one pad only
                        cx, cy = (c[0] + c[2]) / 2, (c[1] + c[3]) / 2
                        def first(g, w=w, h=h, c=c, cx=cx, cy=cy):
                            out = [(cx, c[1] - w / 2 - g, 90)]
                            if w <= 2.9:
                                out += [(cx, c[3] + h / 2 + g, 0), (cx, c[1] - h / 2 - g, 0)]
                            if ref == row[0]:
                                out.append((c[0] - w / 2 - g, cy, 0))
                            if ref == row[-1]:
                                out.append((c[2] + w / 2 + g, cy, 0))
                            return out + [(cx, c[3] + w / 2 + g, 90)]
                        s = spot('F', c, w, h, ref, first=first, only=True, dodges=(False,))
                    else:
                        s = spot('F', c, w, h, ref)
                    if s:
                        add_text(label, 'F', s[0], s[1], s[2], font=font)
                        done = True
                        break
                if done:
                    break
            if not done or label == ref:
                legend.append('%s  %s%s' % (ref, name, '' if done else '  (no mark)'))
            return
        for font in REF_SIZES:
            w, h = measure(ref, *font)
            cy = (c[1] + c[3]) / 2
            s = spot(side, c, w, h, ref, dodges=(False,) if ref in ROWS or ref in MIRRORED else (True, False),
                     first=(lambda g, c=c, h=h, cy=cy: [(c[0] - h / 2 - g, cy, 90)]) if ref in ('R10', 'R11', 'R12', 'R13')
                     else (lambda g, c=c, w=w, h=h: [(c[0] + w / 2, c[3] + h / 2 + g, 0)]) if ref == 'J4'
                     else (lambda g, c=c, w=w, h=h: [(c[2] - w / 2, c[3] + h / 2 + g, 0)]) if ref == 'J5' else None)
            if s:
                break
        if s is None:
            t.SetVisible(False)
            hidden.append(ref)
            return
        style(t, side, *font)
        t.SetPosition(pcbnew.VECTOR2I(MM(OX + s[0]), MM(OY + s[1])))
        for ang in (0, 90):          # a footprint text angle is relative to the footprint: pick the one that draws as asked
            t.SetTextAngle(pcbnew.EDA_ANGLE(ang, pcbnew.DEGREES_T))
            bb = t.GetBoundingBox()
            if (bb.GetWidth() >= bb.GetHeight()) == (s[2] == 0):
                break
        t.SetKeepUpright(True)
        t.SetLocalCoord()
        reserve(side, ink_box(t))


    for fp in order:          # test points first: they need their names more than parts need numbers
        if fp.GetReference().startswith('TP'):
            label(fp)

    for ref in MIRRORED:          # the camera connectors' references go first so both get their matching corner
        label(fps[ref])
    # ---- connector names ------------------------------------------------------------------------
    for ref, name in CONNECTORS.items():
        if ref == 'J10':                 # rev N: printed above, beside the pins it belongs to
            continue
        side, c = court[ref]
        s = None
        if ref in NAME_FIRST:        # rev M: a name with one good place: try that place before the search
            cx, cy = NAME_FIRST[ref]
            w, h = measure(name, *TITLE)
            if free('F', (cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2), ref, False):
                add_text(name, 'F', cx, cy, 0, font=TITLE)
                continue
        for font in (NAME, TITLE):
            w, h = measure(name, *font)
            first = None
            if ref in MIRRORED:      # same spot on both sides: under the connector, at its inboard end
                k = 1 if ref == MIRRORED[0] else -1
                inner = c[2] if k > 0 else c[0]
                first = lambda g, w=w, h=h, c=c, k=k, inner=inner: [(inner - k * (w / 2 - 2.0), c[3] + h / 2 + g, 0),
                                                                    (inner - k * (w / 2 - 2.0), c[1] - h / 2 - g, 0)]
            s = spot('F', c, w, h, ref, first=first, dodges=(False,) if first else (True, False))
            if s:
                break
        if s is None and ref in NAME_SPOTS:
            # hemmed in by its own parts: the name goes in a place picked by hand
            font = TITLE
            w, h = measure(name, *font)
            for cx, cy, rot in NAME_SPOTS[ref]:
                r = (cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2) if rot == 0 else (cx - h / 2, cy - w / 2, cx + h / 2, cy + w / 2)
                if free('F', r, ref, False):
                    s = (cx, cy, rot)
                    break
        if s is None:
            notes.append('no room for the %s name' % name)
            continue
        add_text(name, 'F', s[0], s[1], s[2], font=font)
    for fp in order:
        if not fp.GetReference().startswith('TP') and fp.GetReference() not in MIRRORED:
            label(fp)

    # ---- back: artwork, title lines, connector pin legends -----------------------------------------
    add_art(brand.lockup(LOGO_B[2], 0.35), 'B', LOGO_B[0], LOGO_B[1], mirror=True)
    add_text('LAUNCH MONITOR   TIMING + STROBE BOARD   ' + REV, 'B', 50.0, 67.0, font=(1.5, 0.22))
    add_text('850 nm IR STROBE  -  STEREO CAMERA SYNC  -  ESP32-S3', 'B', 50.0, 69.8, font=(1.2, 0.18))
    for pad in fps['J6'].Pads():          # short names, on the inner side of the pins (rev M: no room on the edge side)
        x1, y1, x2, y2 = box(pad.GetBoundingBox())
        add_text({'1': '3V3', '2': 'SIG', '3': 'INT', '4': 'GND'}[pad.GetNumber()], 'B', x2 + 0.5, (y1 + y2) / 2, font=(0.9, 0.15), anchor='l')
    add_text('MIC SRC', 'B', 1.0, 47.4, font=NAME, anchor='l')
    for ref, (names, where) in BACK_PINS.items():          # headers: pin names beside the pins, then the header's name
        xs, ys, far = [], [], None
        for pad in fps[ref].Pads():
            x1, y1, x2, y2 = box(pad.GetBoundingBox())
            xs += [x1, x2]; ys += [y1, y2]
            if where == 'left':
                add_text(names[pad.GetNumber()], 'B', x1 - 0.5, (y1 + y2) / 2, font=(0.9, 0.15), anchor='r')
            elif where == 'above':
                r = add_text(names[pad.GetNumber()], 'B', (x1 + x2) / 2, y1 - 0.4, rot=90, font=(0.9, 0.15), anchor='b')
                far = r[1] if far is None else min(far, r[1])
            else:
                r = add_text(names[pad.GetNumber()], 'B', (x1 + x2) / 2, y2 + 0.4, rot=90, font=(0.9, 0.15), anchor='t')
                far = r[3] if far is None else max(far, r[3])
        if where == 'left':                     # a column of pins: the header's name above the top pin
            add_text(CONNECTORS[ref], 'B', (min(xs) + max(xs)) / 2, min(ys) - 0.5, font=TITLE, anchor='b')
        elif where == 'below-side':             # rev M: a mounting hole is below the names: the header's name goes beside them, at the pin 1 end
            add_text(CONNECTORS[ref], 'B', min(xs) - 0.8, (max(ys) + far) / 2, font=TITLE, anchor='r')
        elif where == 'above':                  # a row of pins with the names above it: the header's name above the names
            add_text(CONNECTORS[ref], 'B', (min(xs) + max(xs)) / 2, far - 0.5, font=TITLE, anchor='b')
        else:
            add_text(CONNECTORS[ref], 'B', (min(xs) + max(xs)) / 2, far + 0.5, font=TITLE, anchor='t')
    top = H          # radar module: its five pins named on the back, and the module itself
    for pad in fps['A1'].Pads():
        if pad.GetAttribute() != pcbnew.PAD_ATTRIB_PTH:
            continue
        x1, y1, x2, y2 = box(pad.GetBoundingBox())
        r = add_text({'1': 'Q', '2': '5V', '3': 'I', '4': 'GND', '5': 'VCO'}[pad.GetNumber()], 'B', (x1 + x2) / 2, y1 - 0.4, rot=90, anchor='b')
        top = min(top, r[1]); bot = y2
    rx = sum(TO(p.GetPosition().x) - OX for p in fps['A1'].Pads() if p.GetAttribute() == pcbnew.PAD_ATTRIB_PTH) / 5
    add_text('SIDE RADAR', 'B', rx, bot + 2.2, font=NAME)
    add_text('K-LC2 ON FRONT', 'B', rx, bot + 4.4)
    jc = court['J1'][1]
    add_text('USB-C PD', 'B', jc[0] - 6.5, (jc[1] + jc[3]) / 2 - 1.2, font=NAME)          # beside the receptacle, behind its parts
    add_text('15 V IN', 'B', jc[0] - 6.5, (jc[1] + jc[3]) / 2 + 1.2, font=NAME)
    if legend:
        add_text('TEST POINTS', 'B', 91.5, 80.3, font=NAME)          # one column behind the charging resistors, where no pin comes through
        rows = sorted(legend, key=lambda v: int(v.split()[0][2:]))
        half = (len(rows) + 1) // 2
        for i, s in enumerate(rows):
            add_text(s, 'B', 98.5, 82.5 + 1.7 * i, anchor='r')     # rev M: the list stops above the mounting hole
    for ref in ('J4', 'J5'):          # the camera sockets are surface mount: name them on the back too, behind the part
        side, c = court[ref]
        add_text(CONNECTORS[ref], 'B', (c[0] + c[2]) / 2, (c[1] + c[3]) / 2, rot=90, font=NAME)
        pins = sorted((p for p in fps[ref].Pads() if p.GetNumber().isdigit()), key=lambda p: int(p.GetNumber()))
        short = lambda n: 'FSIN' if n.startswith('FSIN') else 'STB' if n.startswith('STROBE') else n
        for p in pins:                # what each camera pin is, inboard of the pads
            x1, y1, x2, y2 = box(p.GetBoundingBox())
            if ref == 'J4':
                add_text(short(netname(p)), 'B', x2 + 0.5, (y1 + y2) / 2, font=(0.9, 0.15), anchor='l')
            else:
                add_text(short(netname(p)), 'B', x1 - 0.5, (y1 + y2) / 2, font=(0.9, 0.15), anchor='r')

    # ---- move ground stitching vias out from under the front print --------------------------------
    front = unary_union(ink['F'])
    copper = []
    for t in b.GetTracks():
        if t.GetClass() != 'PCB_VIA':
            copper.append(LineString([(TO(t.GetStart().x) - OX, TO(t.GetStart().y) - OY),
                                      (TO(t.GetEnd().x) - OX, TO(t.GetEnd().y) - OY)]).buffer(TO(t.GetWidth()) / 2))
    for ref, o in obst['F'] + obst['B']:
        if ref.endswith(':pad'):
            copper.append(sbox(*o))
    tree = STRtree(copper)
    vpos = [(TO(v.GetPosition().x) - OX, TO(v.GetPosition().y) - OY) for v in vias]
    moved = stuck = 0
    for i, v in enumerate(vias):
        x, y = vpos[i]
        p = Point(x, y)
        if front.distance(p) > 0.45:
            continue
        if v.IsLocked() or v.GetNetname() != 'GND' or any(copper[j].distance(p) < 0.35 for j in tree.query(p.buffer(0.4))):
            stuck += 1           # carries a track: leave it where it is
            continue
        done = False
        for rad in (0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5):
            for k in range(16):
                import math
                q = Point(x + rad * math.cos(k * math.pi / 8), y + rad * math.sin(k * math.pi / 8))
                if not (XL + 1.2 < q.x < XR - 1.2 and 1.2 < q.y < H - 1.2) or front.distance(q) < 0.55:
                    continue
                if any(copper[j].distance(q) < 0.6 for j in tree.query(q.buffer(0.7))):
                    continue
                if any(j != i and (q.x - a) ** 2 + (q.y - c2) ** 2 < 1.2 ** 2 for j, (a, c2) in enumerate(vpos)):
                    continue
                v.SetPosition(pcbnew.VECTOR2I(MM(OX + q.x), MM(OY + q.y)))
                vpos[i] = (q.x, q.y)
                moved += 1; done = True
                break
            if done:
                break
        if not done:
            stuck += 1

    # ---- audit: nothing printed on a pad ----------------------------------------------------------
    bad = 0
    for side in ('F', 'B'):
        pads = [sbox(*o) for ref, o in obst[side] if ref.endswith(':pad')]; padrefs = [(ref, o) for ref, o in obst[side] if ref.endswith(':pad')]
        pt = STRtree(pads)
        for g in ink[side]:
            if any(pads[j].intersects(g) for j in pt.query(g)):
                bad += 1
                print('PRINT ON PAD', side, [round(v, 1) for v in g.bounds], [padrefs[j] for j in pt.query(g) if pads[j].intersects(g)][:2])

    for side in ('F', 'B'):
        r = placed[side]
        for i in range(len(r)):
            for j in range(i):
                if hit(r[i], r[j], -0.02):
                    bad += 1
                    print('PRINT OVERLAPS', side, [round(v, 1) for v in r[i]], [round(v, 1) for v in r[j]])

    # outline of the controller board and its antenna end on the fabrication layer, as an assembly aid
    mx0, my0, mx1, my1 = MODULE
    pts = [(mx0, my0), (mx1, my0), (mx1, my1), (mx0, my1), (mx0, my1 - 5.0), (mx0 - 5.8, my1 - 5.0), (mx0 - 5.8, my0 + 5.0), (mx0, my0 + 5.0), (mx0, my0)]
    for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
        s = pcbnew.PCB_SHAPE(b)
        s.SetShape(pcbnew.SHAPE_T_SEGMENT)
        s.SetStart(pcbnew.VECTOR2I(MM(OX + x1), MM(OY + y1))); s.SetEnd(pcbnew.VECTOR2I(MM(OX + x2), MM(OY + y2)))
        s.SetLayer(pcbnew.F_Fab); s.SetWidth(MM(0.1))
        b.Add(s)
    pcbnew.ZONE_FILLER(b).Fill(b.Zones())
    tb = b.GetTitleBlock()
    tb.SetTitle('FlopShot timing and strobe board'); tb.SetRevision(REV.split()[-1]); tb.SetDate('2026-12-06')
    tb.SetCompany('FlopShot'); tb.SetComment(0, 'Four layers: front, ground, ground, back. Not yet built.')
    pcbnew.SaveBoard(dst, b)
    print('references hidden for lack of room (%d):' % len(hidden), ' '.join(hidden) or 'none')
    print('notes:', '; '.join(notes) or 'none')
    print('stitching vias moved from under the print: %d, left in place under print: %d, print clashes: %d' % (moved, stuck, bad))


if __name__ == '__main__':
    import os
    if os.environ.get('PYTHONHASHSEED') != '0':      # fixed hashing, so the same inputs always give the same board
        os.environ['PYTHONHASHSEED'] = '0'
        os.execv(sys.executable, [sys.executable] + sys.argv)
    main(sys.argv[1], sys.argv[2])
