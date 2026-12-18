#!/usr/bin/env python3
"""Silkscreen for the routed rev O board (beginner assembly): each part's reference and value beside it, block names,
boxes round the optional sections, connector and pin names, polarity marks, test point names, and the controller pin
names. The rev N script is in archive/rev-N/generator/finish.py.
Second layout: the emitters are at the top edge; an orientation mark says which edge is up; the FlopShot artwork comes
from logo.py (no font needed); every pin list in the print is made from the netlist, and check_pins() stops the script
if a printed pin list differs from the netlist.
Usage: python3 finish.py <routed.kicad_pcb> <out.kicad_pcb> [<board.net>]"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pcbnew
from outline import OX, OY, W, H, XL, XR, REV, tft
import logo
from sexp import parse

MM, TO = pcbnew.FromMM, pcbnew.ToMM
LABEL = (1.0, 0.15)            # reference and value: 1.0 mm (JLCPCB recommends 1.0 mm, 0.15 mm stroke)
SMALL = (1.0, 0.15)            # rev O fix of the review: no text under 1.0 mm (JLCPCB's recommended height)
NAME = (1.4, 0.2)              # connector and block names
TITLE = (2.0, 0.3)
PAD_GAP = 0.25                 # print to pad copper

CONNECTORS = {'J1': '15V USB-C PD IN', 'J4': 'CAM A', 'J5': 'CAM B', 'J7': 'CAM C', 'J8': 'CAM D', 'J14': 'RADAR 1',
              'J15': 'RADAR 2', 'J6': 'MIC SRC', 'J9': 'GAIN', 'J12': 'DEBUG', 'J13': 'SYNC',
              'D3': '15V OK', 'D5': 'ARMED', 'D8': 'IR ON', 'MK1': 'MIC', 'RV1': 'TRIGGER LEVEL'}
# what each header pin is, printed beside the pins on the front (rev O: a beginner reads the front). Second layout: the
# name of a pin comes from the net on that pin in the netlist (pin_name()), not from a list of pin numbers.
PIN_HEADERS = ('J10', 'J12', 'J13', 'J6', 'J9', 'J4', 'J5', 'J7', 'J8')
SHORT_GND = ('J12', 'J13', 'J9')                    # short ground name 'G' where the pins are close
NET_NAMES = [('/FSIN_', 'TRIG'), ('/STROBE_', 'STRB'), ('/ARM', 'ARM'), ('unconnected-(J10-', 'PARK'), ('unconnected-(', 'NC'),
             ('/SYNC_OUT', 'OUT'), ('/IO', None), ('/MIC_SIG', 'SIG'), ('/MIC_AMP', 'INT'), ('/MIC_GM', '23'), ('/MIC_GH', '105'),
             ('+3V3', '3V3')]
CAM_SKIP_GND = ('J4', 'J5', 'J7', 'J8')             # the camera ports print only their two signal pins on the front


def pin_name(ref, net):
    """The short name printed at a header pin, made from the net on the pin."""
    if net == 'GND':
        return None if ref in CAM_SKIP_GND else ('G' if ref in SHORT_GND else 'GND')
    for head, name in NET_NAMES:
        if net.startswith(head):
            return name if name else net[len(head):]
    raise SystemExit('no print name for net %s at %s' % (net, ref))


def port_name(net):
    """The name of a radar or camera port pin in the pin list on the back, made from the net."""
    if net == 'GND':
        return 'GND'
    n = net.lstrip('/')
    for p in ('R1_', 'R2_', 'I2C_'):
        if n.startswith(p):
            n = n[len(p):]
    n = {'15V': '+15V_EXP', '5V': '+5V', '3V3': '+3V3'}.get(n, n)
    if n.startswith('FSIN_'):
        return 'TRIG+'
    if n.startswith('STROBE_'):
        return 'STROBE+'
    return n


def netlist_pins(path):
    f = lambda n, k: [x for x in n if isinstance(x, list) and x and str(x[0]) == k]
    t = parse(open(path, encoding='utf-8').read())
    pins = {}
    for n in f(f(t, 'nets')[0], 'net'):
        name = str(f(n, 'name')[0][1])
        for x in f(n, 'node'):
            pins[(str(f(x, 'ref')[0][1]), str(f(x, 'pin')[0][1]))] = name
    return pins


def port_list(pins, ref):
    nums = sorted((int(p) for (r, p) in pins if r == ref))
    return [(n, port_name(pins[(ref, str(n))])) for n in nums]


def check_pins(board, netlist):
    """Fail if a pin list printed on the board differs from the netlist: the radar and camera pin lists on the back, and
    the pin names beside the header pins on the front. Returns the number of printed pin names checked."""
    pins = netlist_pins(netlist)
    errors, n = [], 0
    want = {'RADAR PORTS': port_list(pins, 'J14'), 'CAMERA PORTS': port_list(pins, 'J4')}
    for ref in ('J15',):
        if port_list(pins, ref) != want['RADAR PORTS']:
            errors.append('J15 pinout differs from J14 in the netlist')
    for ref in ('J5', 'J7', 'J8'):
        if port_list(pins, ref) != want['CAMERA PORTS']:
            errors.append('%s pinout differs from J4 in the netlist' % ref)
    texts = [t.GetText() for t in board.GetDrawings() if t.GetClass() == 'PCB_TEXT' and t.GetLayer() == pcbnew.B_SilkS]
    for key, lst in want.items():
        got = ' '.join(t for t in texts if t.startswith(key + ':')).split(':', 1)
        tok = got[1].split() if len(got) > 1 else []
        printed = [(int(tok[i]), tok[i + 1]) for i in range(0, len(tok) - 1, 2) if tok[i].isdigit()]
        if printed != lst:
            errors.append('%s printed %s, netlist %s' % (key, printed, lst))
        n += len(printed)
    for (ref, pad, label) in PRINTED_PINS:
        if pin_name(ref, pins[(ref, pad)]) != label:
            errors.append('%s pin %s printed %s, netlist net %s' % (ref, pad, label, pins[(ref, pad)]))
        n += 1
    if errors:
        raise SystemExit('PIN LIST CHECK FAILED:\n  ' + '\n  '.join(errors))
    return n


PRINTED_PINS = []       # (ref, pad, printed name), filled while printing
OPTIONAL = {'OPTIONAL: CAM C': ('J7', 'R53', 'R57', 'R113', 'TP28', 'TP30'),
            'OPTIONAL: CAM D': ('J8', 'R55', 'R58', 'R114', 'TP29', 'TP31'),
            'OPTIONAL: RADAR 1': ('J14', 'F2', 'F3', 'F4', 'R61', 'R62', 'R63'),
            'OPTIONAL: RADAR 2': ('J15', 'F5', 'F6', 'F7', 'R45', 'R46', 'R47', 'R48', 'R64'),
            'OPTIONAL: SYNC': ('U15', 'C105', 'R107', 'J13')}
# block names: wanted place in board coordinates of the second layout; the nearest free place is taken
BLOCKS = [('MIC TRIGGER', 116.0, 31.6), ('MICROPHONE', 121.0, 50.0), ('FLASH LIMITER', 45.0, 29.0), ('GATE DRIVER', 66.0, 57.0),
          ('IR STROBE', 75.0, 37.5), ('15 V INPUT', 12.0, 59.5)]
LOGO_F = (70.0, 58.6, 30.0)           # front artwork: left, top, width (board coordinates), right of the controller's antenna end
                                      # (fix of the review: 30 mm, so that no line of the artwork is thinner than 0.15 mm,
                                      # except the slices of the ball, which touch and print as one disc)
DATE = '2026-12'                      # fix of the review: the revision and the design date in place of 'NOT BUILT'
BODIES = ('R2', 'R3', 'R10', 'R11', 'R12', 'R13', 'R14', 'R15', 'R23', 'R63', 'R64')   # 2512 bodies: no label of another part on them
LOGO_B = (48.0, 40.0, 54.0)           # back artwork (seen from the back the board is turned, so these are front-view coordinates)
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


def main(src, dst, netlist=None):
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
    # fix of the review: the stock outline of J10 drew a box round pins 2 and 3 (the PARK side); it is removed, and a bar
    # with SAFE under pins 1 and 2 is drawn below
    for g, r in fpsilk.get('J10', []):
        fps['J10'].Remove(g)
    silk[:] = [x for x in silk if x[0] != 'J10']
    bodies = []
    for ref in BODIES:
        xs_, ys_ = [], []
        for g in fps[ref].GraphicalItems():
            if g.GetLayer() == pcbnew.F_Fab:
                x1, y1, x2, y2 = box(g.GetBoundingBox()); xs_ += [x1, x2]; ys_ += [y1, y2]
        if xs_:
            bodies.append((min(xs_) + 0.2, min(ys_) + 0.2, max(xs_) - 0.2, max(ys_) - 0.2))
    placed = []
    notes = []

    def free(r, why=False):
        if r[0] < XL + 0.6 or r[1] < 0.6 or r[2] > XR - 0.6 or r[3] > H - 0.6:
            return 'edge' if why else False
        if any(hit(r, p) for p in pads):
            return ('pad', [p for p in pads if hit(r, p)][:2]) if why else False
        if any(hit(r, s, 0.15) for _, s in silk):
            return ('silk', [q for q in silk if hit(r, q[1], 0.15)][:2]) if why else False
        if any(hit(r, q) for q in bodies):
            return 'body' if why else False
        if why:
            return ('text', [o for o in placed if hit(r, o, 0.4)][:2])
        return not any(hit(r, o, 0.4) for o in placed)       # fix of the review: 0.4 mm between texts (was 0.25)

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
            # second layout: beside the part but moved up or down by half a line
            cand += [(c[2] + g + w / 2, cy + d, 0) for d in (-0.7 * h, 0.7 * h)] + [(c[0] - g - w / 2, cy + d, 0) for d in (-0.7 * h, 0.7 * h)]
            if turn:
                cand += [(c[2] + g + h / 2, y, 90) for y in (cy, cy + w / 4, cy - w / 4)] + [(c[0] - g - h / 2, y, 90) for y in (cy, cy + w / 4, cy - w / 4)]
            for x, y, rot in cand:
                if put(s, font, x, y, rot):
                    return True
        return False

    def around_val(c, s, gaps=(0.25, 0.6, 1.0)):
        """The value alone beside its part, after its reference: 1 mm or more from every other text (not the reference),
        so that it cannot be read as the value of another part."""
        w, h = size(s, LABEL)
        cx, cy = (c[0] + c[2]) / 2, (c[1] + c[3]) / 2
        own = placed[-1] if placed else None
        for g in gaps:
            for x, y, rot in [(c[2] + g + w / 2, cy, 0), (c[0] - g - w / 2, cy, 0), (cx, c[1] - g - h / 2, 0), (cx, c[3] + g + h / 2, 0),
                              (c[2] + g + h / 2, cy, 90), (c[0] - g - h / 2, cy, 90)]:
                r = (x - w / 2, y - h / 2, x + w / 2, y + h / 2) if rot == 0 else (x - h / 2, y - w / 2, x + h / 2, y + w / 2)
                if any(hit(r, o, 0.7) for o in placed if o is not own):
                    continue
                if put(s, LABEL, x, y, rot):
                    return True
        return False

    def leader(c, s):
        """Last resort: the reference a few millimetres away, with a thin line to the part."""
        import math
        w, hh = size(s, SMALL)
        cx, cy = (c[0] + c[2]) / 2, (c[1] + c[3]) / 2
        for d in (3.0, 4.0, 5.0, 6.5, 8.0, 10.0, 12.0, 14.0, 16.0, 18.0):
            for k in range(48):
                a = 2 * math.pi * k / 48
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
                if any(hit((u - 0.1, v - 0.1, u + 0.1, v + 0.1), q, 0.2) for u, v in pts[2:] for _, q in silk):
                    continue
                if any(hit((u - 0.1, v - 0.1, u + 0.1, v + 0.1), q, 0.2) for u, v in pts[2:] for q in placed):
                    continue
                if not put(s, SMALL, x, y):          # fix: no leader line without its text
                    continue
                sh = pcbnew.PCB_SHAPE(b)
                sh.SetShape(pcbnew.SHAPE_T_SEGMENT); sh.SetStart(pcbnew.VECTOR2I(MM(OX + px), MM(OY + py)))
                sh.SetEnd(pcbnew.VECTOR2I(MM(OX + qx), MM(OY + qy))); sh.SetLayer(pcbnew.F_SilkS); sh.SetWidth(MM(0.12))
                b.Add(sh)
                placed.append((min(px, qx) - 0.06, min(py, qy) - 0.06, max(px, qx) + 0.06, max(py, qy) + 0.06))
                return True
        return False

    def near(s, font, x, y, reach=8.0, rot=0, clear=0.0):
        """Text s at the free place nearest to (x, y), on a 0.4 mm grid, at most 'reach' away; 'clear': the least distance
        to every other text (more than the usual 0.4 mm)."""
        import math
        steps = int(reach / 0.4)
        cand = sorted(((i * 0.4, j * 0.4) for i in range(-steps, steps + 1) for j in range(-steps, steps + 1)),
                      key=lambda d: math.hypot(*d))
        w, h = size(s, font)
        for dx, dy in cand:
            if math.hypot(dx, dy) > reach:
                break
            if clear:
                r0 = (x + dx - w / 2, y + dy - h / 2, x + dx + w / 2, y + dy + h / 2)
                if any(hit(r0, o, clear) for o in placed):
                    continue
            r = put(s, font, x + dx, y + dy, rot)
            if r:
                return r
        return None

    def art(g_polys, layer, x0, y0):
        """Polygon artwork, already in board coordinates relative to (x0, y0)."""
        for p in g_polys:
            ps = pcbnew.SHAPE_POLY_SET(); ps.NewOutline()
            for px, py in p:
                ps.Append(MM(OX + x0 + px), MM(OY + y0 + py))
            sh = pcbnew.PCB_SHAPE(b); sh.SetShape(pcbnew.SHAPE_T_POLY); sh.SetPolyShape(ps)
            sh.SetFilled(True); sh.SetWidth(0); sh.SetLayer(layer); b.Add(sh)

    def arrow_up(x, y, w=1.6, hh=1.3, layer=pcbnew.F_SilkS):
        art([[(-w / 2, hh / 2), (w / 2, hh / 2), (0, -hh / 2)]], layer, x, y)
        if layer == pcbnew.F_SilkS:
            placed.append((x - w / 2, y - hh / 2, x + w / 2, y + hh / 2))

    # ---- fixed print first: orientation mark, IR caution, artwork, title, block names
    # second layout: the board must hang with the emitters at the top; a mark at the top edge on each side of the emitters
    top_marks = 0
    for x in (42.0, 108.0):
        r = near('THIS EDGE UP', NAME, x, 1.5, reach=4.0)
        if r:
            top_marks += 1
            for ax in (r[0] - 1.4, r[2] + 1.4):
                if free((ax - 0.9, r[1], ax + 0.9, r[3])):
                    arrow_up(ax, (r[1] + r[3]) / 2)
    if top_marks < 2:
        notes.append('orientation mark: %d of 2 printed' % top_marks)
    if not near('INVISIBLE 850 nm IR: DO NOT STARE, USE A CAMERA', SMALL, 75.0, 1.4, reach=2.0):
        notes.append('no room for the IR caution line')
    polys, lw, lh = logo.scaled(LOGO_F[2])
    lb = (LOGO_F[0], LOGO_F[1], LOGO_F[0] + lw, LOGO_F[1] + lh)
    if free(lb):
        art(polys, pcbnew.F_SilkS, LOGO_F[0], LOGO_F[1])
        placed.append(lb)
    else:
        notes.append('no room for the front artwork: %s' % (free(lb, True),))
    for s, x, y in (('TIMING + STROBE  REV %s  %s' % (REV, DATE), (lb[0] + lb[2]) / 2, lb[3] + 1.4),):
        if not near(s, (1.4, 0.2), x, y, reach=5.0):
            notes.append('no room for the title line ' + s)
    # SAFE header J10: a bar under pins 1 (ARM) and 2 (GND) with the word SAFE under it, as on rev N
    p1 = [p for p in fps['J10'].Pads() if p.GetNumber() == '1'][0]
    p2 = [p for p in fps['J10'].Pads() if p.GetNumber() == '2'][0]
    b1, b2 = box(p1.GetBoundingBox()), box(p2.GetBoundingBox())
    yb = max(b1[3], b2[3]) + 0.45
    xa, xb = min(b1[0], b2[0]), max(b1[2], b2[2])
    sh = pcbnew.PCB_SHAPE(b)
    sh.SetShape(pcbnew.SHAPE_T_SEGMENT); sh.SetStart(pcbnew.VECTOR2I(MM(OX + xa), MM(OY + yb)))
    sh.SetEnd(pcbnew.VECTOR2I(MM(OX + xb), MM(OY + yb))); sh.SetLayer(pcbnew.F_SilkS); sh.SetWidth(MM(0.2))
    b.Add(sh)
    placed.append((xa, yb - 0.1, xb, yb + 0.1))
    ws, hs = size('SAFE', LABEL)
    # the word at the end of the bar, beside pin 1 (not under the bar: there it reads as a name of the test point row)
    if not (put('SAFE', LABEL, xb + 0.6 + ws / 2, yb) or put('SAFE', LABEL, xa - 0.6 - ws / 2, yb)
            or put('SAFE', LABEL, (xa + xb) / 2, yb + 1.15)):
        notes.append('no room for SAFE at the bar of J10')
    safe_bar = (xa, xb, yb)
    for s, x, y in BLOCKS:
        if not near(s, NAME, x, y, reach=6.0):
            notes.append('no room for block name ' + s)

    # ---- header pin names (second layout: before the other labels, so that every pin gets its name)
    for ref in PIN_HEADERS:
        names = {p.GetNumber(): pin_name(ref, p.GetNetname()) for p in fps[ref].Pads() if p.GetNumber()}
        names = {k: v for k, v in names.items() if v}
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
                cand = [(c[2] + 0.3 + w / 2 + g, cy, 0) for g in (0.0, 0.4, 0.9, 1.6)] + [(c[0] - 0.3 - w / 2 - g, cy, 0) for g in (0.0, 0.4, 0.9, 1.6)]
                cand += [(c[2] + 0.3 + hh / 2 + g, cy, 90) for g in (0.0, 0.4, 0.9)] + [(c[0] - 0.3 - hh / 2 - g, cy, 90) for g in (0.0, 0.4, 0.9)]
            if not any(put(nm, SMALL, x, y, rot) for x, y, rot in cand):
                notes.append('no room for pin name %s %s' % (ref, pad.GetNumber()))
            else:
                PRINTED_PINS.append((ref, pad.GetNumber(), nm))
    for ref in ('J4', 'J5', 'J7', 'J8'):
        if not around(court[ref], CONNECTORS[ref], NAME, gaps=(0.3, 0.8, 1.4)) and not around(court[ref], CONNECTORS[ref], LABEL, gaps=(0.25, 0.6, 1.0, 1.6)) \
                and not leader(court[ref], CONNECTORS[ref]):
            notes.append('no room for the name ' + CONNECTORS[ref])
    # ---- optional sections: a box and a name
    dashes = []
    groups, away = [], []
    for name, refs in OPTIONAL.items():
        # second layout: the parts of one section can be in two places (for example the port 2 resistors at the
        # controller pins): one box for each group of parts that are within 4 mm of each other
        cl = []
        for q in [court[r] for r in refs if r in court]:
            near_ = [g for g in cl if any(hit(q, o, 4.0) for o in g)]
            merged = [q] + [o for g in near_ for o in g]
            cl = [g for g in cl if g not in near_] + [merged]
        main_ = court[refs[0]]                       # the box goes round the group with the connector
        for g in cl:
            if main_ in g:
                groups.append((name, g))
            else:
                away.append((name, g))
    for name, bx in groups:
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
                placed.append(seg)                   # second layout: the next box's name keeps clear of this box
                sh = pcbnew.PCB_SHAPE(b)
                sh.SetShape(pcbnew.SHAPE_T_SEGMENT); sh.SetStart(pcbnew.VECTOR2I(MM(OX + p0[0]), MM(OY + p0[1])))
                sh.SetEnd(pcbnew.VECTOR2I(MM(OX + p1[0]), MM(OY + p1[1]))); sh.SetLayer(pcbnew.F_SilkS); sh.SetWidth(MM(0.15))
                b.Add(sh)
        w, hh = size(name, SMALL)
        ok = False
        for (x, y) in ((x1 + w / 2 + 0.3, y1 - hh / 2 - 0.6), (x1 + w / 2 + 0.3, y2 + hh / 2 + 0.6), (x2 - w / 2 - 0.3, y1 - hh / 2 - 0.6),
                       (x2 - w / 2 - 0.3, y2 + hh / 2 + 0.6), (x1 + w / 2 + 0.65, y1 + hh / 2 + 0.65), (x2 - w / 2 - 0.65, y2 - hh / 2 - 0.65)):
            if y - hh / 2 < 1.2:                        # not at the board edge
                continue
            if put(name, SMALL, x, y):
                ok = True
                break
        if not ok:
            for (x, y) in ((x2 + hh / 2 + 0.6, (y1 + y2) / 2), (x1 - hh / 2 - 0.6, (y1 + y2) / 2)):
                if put(name, SMALL, x, y, rot=90):
                    ok = True
                    break
        if not ok:       # second layout: the word OPTIONAL alone, on the box edge, where the full name does not fit
            w2, h2 = size('OPTIONAL', SMALL)
            for (x, y, rot) in ((x2 + h2 / 2 + 0.6, (y1 + y2) / 2, 90), (x1 - h2 / 2 - 0.6, (y1 + y2) / 2, 90),
                                ((x1 + x2) / 2, y2 + h2 / 2 + 0.6, 0), ((x1 + x2) / 2, y1 - h2 / 2 - 0.6, 0),
                                (x2 - h2 / 2 - 0.65, (y1 + y2) / 2, 90), (x1 + h2 / 2 + 0.65, (y1 + y2) / 2, 90)):
                if put('OPTIONAL', SMALL, x, y, rot=rot):
                    ok = True
                    notes.append('box %s: the word OPTIONAL only' % name)
                    break
        if not ok:
            notes.append('no room for the name of ' + name)


    # ---- controller pin names between the socket rows (each row's names on the side toward the other row)
    rowy = {r: sum(TO(p.GetPosition().y) - OY for p in fps[r].Pads()) / len(list(fps[r].Pads())) for r in ('J2', 'J3')}
    for ref, names in PINS.items():
        toward = 1 if rowy['J3' if ref == 'J2' else 'J2'] > rowy[ref] else -1
        for pad in fps[ref].Pads():
            x1, y1, x2, y2 = box(pad.GetBoundingBox())
            nm = names[int(pad.GetNumber()) - 1]
            cy = (y1 + y2) / 2
            ok = any(put(nm, SMALL, (x1 + x2) / 2, cy + d * toward) for d in (2.3, 2.7, 3.1))
            if not ok and not any(put(nm, SMALL, (x1 + x2) / 2, cy - d * toward) for d in (2.3, 2.7)):
                notes.append('no room for controller pin name %s %s' % (ref, nm))
    xs = sorted(TO(p.GetPosition().x) - OX for p in fps['J2'].Pads())
    p1x = TO([p for p in fps['J2'].Pads() if p.GetNumber() == '1'][0].GetPosition().x) - OX
    usb_left = p1x > (xs[0] + xs[-1]) / 2                     # second layout: pin 1 (antenna end) at the right
    mid = (rowy['J2'] + rowy['J3']) / 2
    near('ESP32-S3 BOARD, DEVKITC-1 PIN ORDER', LABEL, (xs[0] + xs[-1]) / 2, mid - 1.0, reach=3.0) or notes.append('no room for the controller title')
    near('ROWS 25.4 MM APART (N16R8 MODULE)', LABEL, (xs[0] + xs[-1]) / 2, mid + 1.0, reach=3.0) or notes.append('no room for the row note')
    for ref in ('J3', 'J2'):
        any(put(ref, LABEL, x, rowy[ref] + dy) for x in (xs[-1] + 2.3, xs[0] - 3.0) for dy in (0.0, -2.0, 2.0)) or notes.append('no room for ' + ref)
    if usb_left:
        near('ANTENNA END >', SMALL, xs[-1] - 6.0, mid + 3.5, reach=3.0) or notes.append('no room for ANTENNA END')
        near('< USB END', SMALL, xs[0] + 4.0, mid + 3.5, reach=3.0) or notes.append('no room for USB END')
    else:
        near('< ANTENNA END', SMALL, xs[0] + 6.0, mid + 3.5, reach=3.0) or notes.append('no room for ANTENNA END')
        near('USB END >', SMALL, xs[-1] - 4.0, mid + 3.5, reach=3.0) or notes.append('no room for USB END')

    # ---- rev O fix of the review: the parts that the guide names, and the timing parts, get their labels first
    early = set()
    missing_val = []          # early parts whose value found no place beside the part: printed later as 'REF VALUE' nearby
    # fix of the review of the second layout: each fuse label in line with its own fuse (turned, above or below it)
    for ref in ('F2', 'F3', 'F4', 'F5', 'F6', 'F7'):
        val = short_value(ref, fps[ref].GetValue())
        c = court[ref]
        s_ = '%s %s' % (ref, val)
        w_, h_ = size(s_, LABEL)
        cx_ = (c[0] + c[2]) / 2
        if any(put(s_, LABEL, cx_, y_, 90) for y_ in (c[1] - 0.3 - w_ / 2, c[3] + 0.3 + w_ / 2, c[1] - 0.7 - w_ / 2, c[3] + 0.7 + w_ / 2)):
            early.add(ref)
    for ref in ('J4', 'J5', 'J7', 'J8'):      # the camera connector references inside their boxes, next to the connector
        if around(court[ref], ref, LABEL, gaps=(0.25, 0.6, 1.0)) or leader(court[ref], ref):
            early.add(ref)
    for ref in ('Q1', 'C103', 'R33', 'C30', 'R35', 'C34', 'R32', 'R101', 'R15', 'R85', 'R112', 'R114', 'R58', 'R36', 'R46', 'R47',
                'R48', 'U15', 'R54', 'R21', 'R37', 'R38'):
        if ref in early:
            continue
        val = short_value(ref, fps[ref].GetValue())
        c = court[ref]
        if ref == 'Q1':          # fix of the review: the label beside the body, joined to it, not in the row of other labels
            ok = leader(c, '%s %s' % (ref, val)) or around(c, '%s %s' % (ref, val), LABEL)
        else:                    # the value matters most on the timing parts: a leader line before the reference alone
            short = val.replace(' C0G', '')
            ok = (around(c, '%s %s' % (ref, val), LABEL, gaps=(0.25, 0.6, 1.0), turn=True) or leader(c, '%s %s' % (ref, val))
                  # fix of the review: the full value (with C0G) before a shorter value; the value may have its own leader
                  or (around(c, ref, LABEL, gaps=(0.25, 0.6, 1.0)) and (around_val(c, val) or leader(c, val)
                                                                         or missing_val.append(ref) or True))
                  or (leader(c, ref) and (missing_val.append(ref) or True)))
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
    full += sum(1 for r in early if short_value(r, fps[r].GetValue()))
    refonly += sum(1 for r in early if not short_value(r, fps[r].GetValue()))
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
    rest3 = []
    for ref in rest2:              # second layout: reference on one side of the part, value on another side
        val, c = vals[ref], court[ref]
        if val:
            n0 = len(placed)
            if around(c, ref, LABEL, gaps=(0.25, 0.6)):
                if around_val(c, val, gaps=(0.25, 0.6)):
                    full += 1
                    continue
                refonly += 1
                notes.append('value not printed: %s %s' % (ref, val))
                continue
        rest3.append(ref)
    for ref in rest3:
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

    # parts of an optional section far from its connector (the radar resistors at the controller pins): a short note
    # beside each group, after all the labels so that it takes no label's place
    for name, g in away:
        refs_ = sorted([r for r in OPTIONAL[name] if court.get(r) in g], key=lambda r: int(r[1:]))
        s_ = '%s: %s, OPTIONAL' % (' '.join(refs_), name.split(': ')[1])
        x1, y1, x2, y2 = min(q[0] for q in g), min(q[1] for q in g), max(q[2] for q in g), max(q[3] for q in g)
        if not near(s_, SMALL, (x1 + x2) / 2, y2 + 1.4, reach=8.0):
            notes.append('no room for the optional note ' + s_)

    if 'C30' in missing_val or 'C34' in missing_val:     # the two timing capacitors: one note under the block name
        both = [r for r in ('C30', 'C34') if r in missing_val]
        s_ = '%s: %s' % (', '.join(both), short_value('C30', fps['C30'].GetValue()))
        if near(s_, LABEL, 45.0, 31.4, reach=10.0, clear=0.8):
            notes.append('value printed beside the block name FLASH LIMITER: ' + s_)
            missing_val = [r for r in missing_val if r not in both]
    for ref in missing_val:     # fix of the review: the value of a safety or timing part, with its reference, in the nearest free place
        c = court[ref]
        s_ = '%s %s' % (ref, short_value(ref, fps[ref].GetValue()))
        if not near(s_, LABEL, (c[0] + c[2]) / 2, (c[1] + c[3]) / 2, reach=18.0, clear=1.0):
            notes.append('value not printed: ' + s_)
        else:
            notes.append('value printed apart from the part, with its reference: ' + s_)

    # ---- back: artwork, the orientation mark, the camera and radar port pin lists (made from the netlist), the title
    # The back is seen mirrored: x_back = W - x. LOGO_B gives the place seen from the back.
    polys, lw, lh = logo.scaled(LOGO_B[2], mirror=True)
    tht = [box(p.GetBoundingBox()) for fp in b.GetFootprints() for p in fp.Pads()
           if p.GetAttribute() in (pcbnew.PAD_ATTRIB_PTH, pcbnew.PAD_ATTRIB_NPTH)]
    spot = None
    for dy in [0.5 * i for i in range(0, 60)]:          # the wanted place first, then lower, clear of through-hole pads
        for dx in (0.0, -4.0, 4.0, -8.0, 8.0, -12.0, 12.0):
            x0, y0 = W - LOGO_B[0] - lw + dx, LOGO_B[1] + dy
            r = (x0, y0, x0 + lw, y0 + lh)
            if r[3] < H - 1.0 and r[0] > 1.0 and r[2] < W - 1.0 and not any(hit(r, q, 0.6) for q in tht):
                spot = (x0, y0)
                break
        if spot:
            break
    if spot:
        art(polys, pcbnew.B_SilkS, *spot)
        print('back artwork at x %.1f to %.1f, y %.1f to %.1f (front view)' % (spot[0], spot[0] + lw, spot[1], spot[1] + lh))
    else:
        notes.append('no room for the back artwork')
    back_y = (spot[1] + lh + 2.0) if spot else 64.0
    pinsrc = {(r, p.GetNumber()): p.GetNetname() for r in ('J4', 'J14') for p in fps[r].Pads()}
    if netlist:
        pinsrc = netlist_pins(netlist)
    cam = ' '.join('%d %s' % q for q in port_list(pinsrc, 'J4'))
    rad = ' '.join('%d %s' % q for q in port_list(pinsrc, 'J14'))
    for i, s in enumerate(('TOP EDGE: THIS EDGE UP (EMITTERS AT THE TOP)',
                           'CAMERA PORTS: ' + cam,
                           'RADAR PORTS: ' + rad,
                           'TIMING + STROBE REV %s %s - TWO LAYERS' % (REV, DATE),
                           'ASSEMBLY: hardware/docs/assembly-guide-rev-O.md')):
        put(s, LABEL, W / 2, (2.0 if i == 0 else back_y + 2.0 * i), layer=pcbnew.B_SilkS)
    for x in (W / 2 - 28.0, W / 2 + 28.0):
        arrow_up(x, 2.0, layer=pcbnew.B_SilkS)
    # fix of the review: the through-hole joints are made from the back; connector names and SAFE / PARK at J10 there too
    bplaced = []

    def bput(s_, x, y, rot=0):
        t = make(s_, LABEL, x, y, rot, pcbnew.B_SilkS)
        r = box(t.GetEffectiveTextShape().BBox())
        if r[0] < 0.6 or r[1] < 0.6 or r[2] > W - 0.6 or r[3] > H - 0.6:
            return False
        if any(hit(r, q, 0.3) for q in tht) or any(hit(r, q, 0.4) for q in bplaced):
            return False
        if spot and hit(r, (spot[0], spot[1], spot[0] + lw, spot[1] + lh), 0.3):
            return False
        if hit(r, (W / 2 - 45, back_y + 0.5, W / 2 + 45, back_y + 11.0)) or r[1] < 3.2:
            return False
        b.Add(t); bplaced.append(r)
        return True
    sh = pcbnew.PCB_SHAPE(b)
    sh.SetShape(pcbnew.SHAPE_T_SEGMENT); sh.SetStart(pcbnew.VECTOR2I(MM(OX + safe_bar[0]), MM(OY + safe_bar[2])))
    sh.SetEnd(pcbnew.VECTOR2I(MM(OX + safe_bar[1]), MM(OY + safe_bar[2]))); sh.SetLayer(pcbnew.B_SilkS); sh.SetWidth(MM(0.2))
    b.Add(sh)
    bplaced.append((safe_bar[0], safe_bar[2] - 0.1, safe_bar[1], safe_bar[2] + 0.1))
    bput('SAFE', (safe_bar[0] + safe_bar[1]) / 2, safe_bar[2] + 1.15) or notes.append('back: no room for SAFE at J10')
    p3 = box([p for p in fps['J10'].Pads() if p.GetNumber() == '3'][0].GetBoundingBox())
    any(bput('PARK', (p3[0] + p3[2]) / 2 + dx, p3[3] + dy) for dx, dy in ((0, 1.6), (-0.8, 1.6), (0, -1.6), (-3.0, 0.0))) \
        or notes.append('back: no room for PARK at J10')
    nb = 0
    for ref, s_ in list(CONNECTORS.items()) + [('J2', 'CONTROLLER J2'), ('J3', 'CONTROLLER J3'), ('J10', 'SAFE HEADER J10')]:
        if ref not in court or not any(p.GetAttribute() == pcbnew.PAD_ATTRIB_PTH for p in fps[ref].Pads()):
            continue
        c = court[ref]
        w_, h_ = size(s_, LABEL)
        cx_, cy_ = (c[0] + c[2]) / 2, (c[1] + c[3]) / 2
        cand = [(cx_, c[1] - 0.4 - h_ / 2, 0), (cx_, c[3] + 0.4 + h_ / 2, 0), (c[2] + 0.4 + w_ / 2, cy_, 0), (c[0] - 0.4 - w_ / 2, cy_, 0),
                (c[2] + 0.4 + h_ / 2, cy_, 90), (c[0] - 0.4 - h_ / 2, cy_, 90), (cx_, c[1] - 1.2 - h_ / 2, 0), (cx_, c[3] + 1.2 + h_ / 2, 0)]
        if any(bput(s_, x, y, rot) for x, y, rot in cand):
            nb += 1
        else:
            notes.append('back: no room for the name ' + s_)
    print('back: %d connector names' % nb)

    if netlist:
        print('pin list check: %d printed pin names agree with the netlist' % check_pins(b, netlist))
    pcbnew.SaveBoard(dst, b)
    print('labels: %d with value, %d reference only, %d nothing' % (full, refonly, none))
    for n in notes:
        print('PRINT', n)


def pinx_mid(fps):
    pads = list(fps['J2'].Pads())
    xs = [TO(p.GetPosition().x) - OX for p in pads]
    return (min(xs) + max(xs)) / 2


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else None)
