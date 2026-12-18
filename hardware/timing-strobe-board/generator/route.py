#!/usr/bin/env python3
"""Grid router for the timing-strobe-board. Routes every net that pcbgen.py left open,
on a 0.1 mm grid with exact clearance bookkeeping.

- The back is one ground plane. Ground pads get a short stub and a via down to it, so there are
  no ground tracks. A ground fill is added on the front at the end.
- Tracks prefer straight runs: every bend costs extra, and so does running close to other copper.
- A net that cannot get through rips up the routed nets in its way and they are routed again.

Usage: python3 route.py <in.kicad_pcb> <out.kicad_pcb>"""
import sys, math, heapq, time, os
import numpy as np
import pcbnew
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from outline import OX, OY, W, H, XL, XR, LAYERS, tf_rect

# Rev O: two copper layers. The back is a ground plane with as few tracks as possible; ground pads reach it through a
# via (surface-mount) or directly (through-hole). Under the strobe block the back carries ground only.
RES = 0.1


def _ys(boxes, block='MAIN'):
    """Second layout: the areas below are written in first-layout table coordinates (as pcbgen.py's tables); move a
    rectangle, or a list of them, with its block onto the board (outline.tf_rect)."""
    if boxes and isinstance(boxes[0], (tuple, list)):
        return [_ys(b, block) for b in boxes]
    return tf_rect(block, boxes)


NX, NY = int(round(W / RES)) + 1, int(round(H / RES)) + 1
CLR = 0.2                      # copper to copper
EPS = 0.011
HALF = {'sig': 0.125, 'pwr': 0.25, 'via': 0.3}
WIDTH = {'sig': 0.25, 'pwr': 0.5}
NARROW = 0.55                  # a pad narrower than this cannot take a 0.5 mm track
VIA_D, VIA_DRILL = 0.6, 0.3
EDGE = 0.4                     # copper to board edge
PWR_NETS = {'+15V', '+5V', '/VBUS', '/VIN_F', '/VBANK', '/SW', '/ISENSE', '/GATE_Q', '/SNUB', '/DRV_VDD',
            'Net-(U1-OUTH)', 'Net-(U1-OUTL)', '/R1_15V', '/R2_15V'}
LAST = ['+15V', '+5V', '+3V3']
FIRST = ['/GATE_LOGIC', '/GATE_DRV', '/ARM', '/FLASH_CMD', '/R1_MCLK', '/MCLK_MCU', '/R2_MCLK', '/R2_MCLK_MCU', '/MIC_TRIG_N',
         '/FSIN_A_CMD', '/STB_A', '/FSIN_B_CMD', '/STB_B']   # these get the direct paths, before the board fills up
NO_RIP = ('/GATE_LOGIC', '/GATE_DRV')        # the gate signal is never taken up to let another net through
# Front areas reserved for the hand-drawn strobe copper: emitter strings, string resistors, both buses.
STROBE_ONLY = [(46.4, 77.0, 83.6, 110.0), (29.5, 100.6, 100.5, 110.0)]    # second layout: bus 2.5 mm longer at each end
STROBE_ONLY = _ys(STROBE_ONLY)
# Back areas that carry ground only: the plane under the whole strobe block (bank capacitors, strings, switch, driver)
BACK_GND_ONLY = [(20.5, 76.0, 110.0, 110.0), (44.0, 54.0, 84.0, 76.0)]      # second layout: bank capacitors 2.5 mm further out
BACK_GND_ONLY = _ys(BACK_GND_ONLY)
ANTENNA = (62.0, 23.0, 71.6, 43.0)          # rev O: the controller board's antenna overhang (no copper fill)
ANTENNA = _ys(ANTENNA, 'CTRL')
HOLE_KEEPOUT = 3.3                       # radius around M3 holes (screw head)
VIA_SPACING = 0.62                       # minimum centre distance between two vias
VIA_COST, GND_VIA_COST, B_COST = 30.0, 4.0, 3.0      # two layers: the back is the plane, so a track there costs more
PAD_VIA_GAP, PAD_VIA_GAP_FINE = 0.45, 0.55   # via centre to the edge of a surface-mount pad
FINE_PAD = 0.62                              # a pad narrower than this counts as fine pitch
FINE_REFS = ('J1',)                          # parts whose pads always get the larger gap
NO_BACK = [(2.0, 14.0, 52.0, 52.0)]          # the microphone block: little back-side traffic under it
NO_BACK = _ys(NO_BACK, 'MIC')
NO_BACK_COST = 8.0
J1_BODY = (0.0, 85.0, 5.8, 97.0)             # under the USB-C receptacle's shell: ground only on the front
J1_BODY = _ys(J1_BODY, 'PD')
HEADER_GAP = 0.7                             # rev O: other nets stay this much further from hand-soldered pins, on both layers
SOCKET_WALLS = ('J2', 'J3')                  # rev O: no track passes between two pins of either socket row, on either layer
AVOID_COST = 400.0
_DRIVER = (66.0, 54.0, 84.0, 77.0)           # gate driver and gate track
_DRIVER = _ys(_DRIVER)
NET_AVOID = {}
for _n in ('/STROBE_A', '/STROBE_B', '/STB_A', '/STB_B', '/FSIN_A_CMD', '/FSIN_B_CMD', '/FSIN_A', '/FSIN_B',
           '/STROBE_C', '/STROBE_D', '/STB_C', '/STB_D', '/FSIN_C_CMD', '/FSIN_D_CMD', '/FSIN_C', '/FSIN_D'):
    NET_AVOID[_n] = [_DRIVER]            # camera timing nets stay away from the gate drive, on both layers
_SWN = ('/SW', '/ISENSE', '/SNUB', '/GATE_Q', '/VBANK', '/STR1_', '/STR2_', '/STR3_', '/STR4_', '/STR5_', '/STR6_', 'GND')
FRONT_ZONES = [((2.0, 14.0, 52.0, 52.0), ('/MIC_', 'GND', '+3V3', '+5V')),                       # microphone stage and trigger
               ((49.0, 60.0, 66.0, 77.0), _SWN),                                                 # MOSFET, sense resistor, snubber
               ((0.0, 83.0, 24.0, 100.0), ('/PD_', '/CC', '/VBUS', '/VIN_F', 'GND', '+15V'))]    # USB-C PD input
FRONT_ZONES = [(_ys(z, blk), a) for (z, a), blk in zip(FRONT_ZONES, ('MIC', 'MAIN', 'PD'))]
STRINGS = _ys((46.0, 77.0, 84.0, 110.0))       # the emitter strings and string resistors (stitching of the front fill)
STRINGS_IN = _ys((46.5, 77.0, 84.0, 108.0))
EDGE_BAND, EDGE_COST = 2.0, 3.0                 # a track within 2 mm of the board edge costs four times as much
FRONT_ONLY = ('/MIC_AN', '/MIC_AMP', '/MIC_AG', '/MIC_OUT', '/MIC_AP', '/GATE_DRV', '/GATE_LOGIC',
              '/I2C_SCL', '/I2C_SDA')        # fix of the review: the I2C lines do not run on the back under the radar 2 lines
# fix of the review of the second layout: the nets that must leave the space between the socket rows cross the antenna
# area by the shortest way; every other net keeps out of it, and no via is in it (the rule area forbids vias)
SIGNAL_BACK_COST = 40.0           # fix of the review: every signal net pays this for each 0.1 mm on the back (short crossings only)
# fix of the review: the radar clock and the camera A trigger keep 1 mm (edge to edge) apart
PAIR_GAP = {'/R1_MCLK': ('/FSIN_A_CMD',), '/FSIN_A_CMD': ('/R1_MCLK',), '/R2_MCLK': ('/FSIN_A_CMD', '/FSIN_B_CMD'),
            '/FSIN_B_CMD': ('/R2_MCLK',)}
PAIR_MM = 1.0
# fix of the review: the I2C clock does not run on the back under the radar 2 lines (bottom band, controller to the ports)
BACK_AVOID = {}
ANTENNA_OK = ('/R1_MCLK', '/R1_BCLK', '/R1_WS', '/R1_DATA', '/VBANK_SNS')
ANTENNA_COST = 40.0
ANTENNA_BLOCK = 5000.0                # every other net: only if there is no other way
# fix of the review: copper of other nets keeps this far (mm, edge to edge) from these nets, outside the named parts
GUARD = {'/GATE_DRV': (1.0, ('U1', 'C103', 'R34'))}
NET_AVOID['/MIC_TRIG_N'] = [_DRIVER]
NET_AVOID['/GATE_LOGIC'] = [_ys((2.0, 14.0, 52.0, 52.0), 'MIC')]     # the gate logic to U15 keeps clear of the microphone stage
TURN, TIGHT = 3.0, 0.8                   # cost of a bend, and of each step taken close to other copper
MM, TO = pcbnew.FromMM, pcbnew.ToMM
F, B = 0, 1
LAYER = {F: pcbnew.F_Cu, B: pcbnew.B_Cu}
PLANE = NY * NX
MOVES = ((1, 0, 1.0), (-1, 0, 1.0), (0, 1, 1.0), (0, -1, 1.0))    # tracks run square; corners are chamfered afterwards
CHAMFER = 6                              # longest corner chamfer, in grid cells


def cidx(l, iy, ix):
    return (l * NY + iy) * NX + ix


def cell(i):
    l, rem = divmod(i, PLANE)
    iy, ix = divmod(rem, NX)
    return (l, iy, ix)


def narrow(pad):
    x1, y1, x2, y2 = pad['box']
    return min(x2 - x1, y2 - y1) < NARROW


class Router:
    def __init__(self, board):
        self.board = board
        self.own = {c: np.zeros((2, NY, NX), np.int16) for c in HALF}
        self.flat = {c: memoryview(self.own[c].reshape(-1)) for c in HALF}
        self.cost = np.ones((2, NY, NX), np.float32)
        self.cost[B] = B_COST
        for (x1, y1, x2, y2) in NO_BACK:
            self.cost[B, int(y1 / RES):int(y2 / RES) + 1, int(x1 / RES):int(x2 / RES) + 1] = NO_BACK_COST
        k = int(EDGE_BAND / RES)
        kl, kr = int((XL + EDGE_BAND) / RES), int((W - XR + EDGE_BAND) / RES)
        for sl in ((slice(None), slice(0, k), slice(None)), (slice(None), slice(NY - k, NY), slice(None)),
                   (slice(None), slice(None), slice(0, kl)), (slice(None), slice(None), slice(NX - kr, NX))):
            self.cost[sl] += EDGE_COST
        self.costf = memoryview(self.cost.reshape(-1))
        self.novia = np.zeros((NY, NX), np.uint8)
        self.noviaf = memoryview(self.novia.reshape(-1))
        self.netid, self.netname = {}, {}
        self.new_tracks = self.new_vias = 0
        self.load()

    # ---------------------------------------------------------- bookkeeping
    def nid(self, name):
        if name not in self.netid:
            self.netid[name] = len(self.netid) + 1
            self.netname[self.netid[name]] = name
        return self.netid[name]

    def mark_rect(self, layers, x1, y1, x2, y2, net):
        for c, h in HALF.items():
            infl = CLR + h + EPS
            a = max(0, int(math.ceil((x1 - infl) / RES - 1e-6)))
            b = min(NX - 1, int(math.floor((x2 + infl) / RES + 1e-6)))
            cc = max(0, int(math.ceil((y1 - infl) / RES - 1e-6)))
            d = min(NY - 1, int(math.floor((y2 + infl) / RES + 1e-6)))
            if a > b or cc > d:
                continue
            for l in layers:
                r = self.own[c][l, cc:d + 1, a:b + 1]
                if net < 0:
                    r[:] = -1
                else:
                    r[(r != 0) & (r != net)] = -1
                    r[r == 0] = net

    def mark_novia(self, x1, y1, x2, y2, m):
        a, b = max(0, int(math.ceil((x1 - m) / RES - 1e-6))), min(NX - 1, int(math.floor((x2 + m) / RES + 1e-6)))
        c, d = max(0, int(math.ceil((y1 - m) / RES - 1e-6))), min(NY - 1, int(math.floor((y2 + m) / RES + 1e-6)))
        if a <= b and c <= d:
            self.novia[c:d + 1, a:b + 1] = 1

    def mark_seg(self, layer, p1, p2, w, net):
        (x1, y1), (x2, y2) = p1, p2
        if abs(x1 - x2) < 1e-6 or abs(y1 - y2) < 1e-6:
            self.mark_rect([layer], min(x1, x2) - w / 2, min(y1, y2) - w / 2, max(x1, x2) + w / 2, max(y1, y2) + w / 2, net)
            return
        n = max(1, int(math.ceil(math.hypot(x2 - x1, y2 - y1) / 0.06)))
        for i in range(n + 1):
            x, y = x1 + (x2 - x1) * i / n, y1 + (y2 - y1) * i / n
            self.mark_rect([layer], x - w / 2, y - w / 2, x + w / 2, y + w / 2, net)

    # ---------------------------------------------------------- read the board
    def load(self):
        b = self.board
        self.pads = {}                       # net -> list of pad dicts
        for fp in b.GetFootprints():
            for p in fp.Pads():
                bb = p.GetBoundingBox()
                x1, y1, x2, y2 = TO(bb.GetLeft()) - OX, TO(bb.GetTop()) - OY, TO(bb.GetRight()) - OX, TO(bb.GetBottom()) - OY
                cx, cy = TO(p.GetPosition().x) - OX, TO(p.GetPosition().y) - OY
                att = p.GetAttribute()
                if att == pcbnew.PAD_ATTRIB_NPTH:
                    d = TO(p.GetDrillSize().x)
                    r = HOLE_KEEPOUT if d > 2.0 else d / 2 + 0.05      # mounting hole, or a connector's locating peg
                    self.mark_rect([F, B], cx - r, cy - r, cx + r, cy + r, -1)
                    continue
                if fp.GetReference().startswith('FID'):     # fiducial: 0.6 mm clearance and a 2 mm mask opening
                    g = 0.45
                    x1, y1, x2, y2 = x1 - g, y1 - g, x2 + g, y2 + g
                layers = [F, B] if att == pcbnew.PAD_ATTRIB_PTH else ([B] if fp.IsFlipped() else [F])
                name = p.GetNetname()
                net = self.nid(name) if name else -1
                self.mark_rect(layers, x1, y1, x2, y2, net)
                if att == pcbnew.PAD_ATTRIB_PTH:
                    self.mark_novia(x1, y1, x2, y2, 0.32)
                    if fp.GetReference()[0] in 'JMR' and net > 0:      # connectors, the microphone, the trimmer: soldered by hand
                        g = HEADER_GAP
                        self.mark_rect([F, B], x1 - g, y1 - g, x2 + g, y2 + g, net)
                else:           # no via in or against a pad: the ring stays clear of it, so the hole cannot draw solder
                    fine = min(x2 - x1, y2 - y1) < FINE_PAD or fp.GetReference() in FINE_REFS
                    self.mark_novia(x1, y1, x2, y2, PAD_VIA_GAP_FINE if fine else PAD_VIA_GAP)
                if name:
                    self.pads.setdefault(name, []).append(dict(ref=fp.GetReference(), num=p.GetNumber(), layers=layers,
                                                               box=(x1, y1, x2, y2), c=(cx, cy)))
        x1, y1, x2, y2 = J1_BODY
        self.mark_rect([F], x1, y1, x2, y2, self.nid('GND'))
        # rev O: wall off every gap of both socket rows, on both layers, and the ends of the rows toward the board edge
        for ref in SOCKET_WALLS:
            row = sorted((TO(p.GetPosition().x) - OX, TO(p.GetPosition().y) - OY) for p in b.FindFootprintByReference(ref).Pads())
            for (xa, ya), (xb, yb) in zip(row, row[1:]):
                xc = (xa + xb) / 2
                self.mark_rect([F, B], xc - 0.05, ya - 0.5, xc + 0.05, ya + 0.5, -1)
            if row[0][0] - XL < XR - row[-1][0]:      # second layout: the USB end of the rows is at the left edge
                self.mark_rect([F, B], XL, row[0][1] - 0.5, row[0][0] - 0.8, row[0][1] + 0.5, -1)
            else:
                self.mark_rect([F, B], row[-1][0] + 0.8, row[-1][1] - 0.5, W, row[-1][1] + 0.5, -1)
        self.manual = {}                     # net -> list of cell sets, one per track or via on the board
        self.viacells = set()
        self.rcell = {}                      # cell -> net id, for copper this router added
        self.rtracks = {}                    # net -> track and via objects this router added
        self.hard = None
        for t in sorted(b.GetTracks(), key=lambda t: 0 if t.IsLocked() else 1):
            if self.hard is None and not t.IsLocked():
                self.freeze()
            name = t.GetNetname()
            net = self.nid(name)
            if t.Type() == pcbnew.PCB_VIA_T:
                x, y = TO(t.GetPosition().x) - OX, TO(t.GetPosition().y) - OY
                r = TO(t.GetWidth(pcbnew.F_Cu)) / 2      # KiCad 9+: a via has a width per layer
                self.mark_rect([F, B], x - r, y - r, x + r, y + r, net)
                self.mark_novia(x, y, x, y, VIA_SPACING + 0.05)
                ix, iy = int(round(x / RES)), int(round(y / RES))
                cells = {(F, iy, ix), (B, iy, ix)}
                self.viacells |= cells
            else:
                l = F if t.GetLayer() == pcbnew.F_Cu else B
                p1 = (TO(t.GetStart().x) - OX, TO(t.GetStart().y) - OY)
                p2 = (TO(t.GetEnd().x) - OX, TO(t.GetEnd().y) - OY)
                self.mark_seg(l, p1, p2, TO(t.GetWidth()), net)
                n = max(1, int(math.ceil(math.hypot(p2[0] - p1[0], p2[1] - p1[1]) / 0.05)))
                cells = set()
                for i in range(n + 1):
                    x, y = p1[0] + (p2[0] - p1[0]) * i / n, p1[1] + (p2[1] - p1[1]) * i / n
                    cells.add((l, int(round(y / RES)), int(round(x / RES))))
            self.manual.setdefault(name, []).append(cells)
            if not t.IsLocked():
                for c in cells:
                    self.rcell[c] = net
                self.rtracks.setdefault(name, []).append(t)
        if self.hard is None:
            self.freeze()

    def freeze(self):
        """Snapshot the obstacle maps as they stand with only pads and hand-drawn copper in them."""
        for c, h in HALF.items():
            k = int(math.ceil((EDGE + h) / RES))
            o = self.own[c]
            kl, kr = int(math.ceil((XL + EDGE + h) / RES)), int(math.ceil((W - XR + EDGE + h) / RES))
            o[:, :k, :] = -1; o[:, -k:, :] = -1; o[:, :, :kl] = -1; o[:, :, -kr:] = -1
            for (x1, y1, x2, y2) in (STROBE_ONLY if RESERVE[0] else []):
                r = o[F, int(y1 / RES):int(y2 / RES) + 1, int(x1 / RES):int(x2 / RES) + 1]
                r[r == 0] = -1
            gnd = self.nid('GND')
            for (x1, y1, x2, y2) in BACK_GND_ONLY:      # the back under the strobe block: ground only
                r = o[B, int(y1 / RES):int(y2 / RES) + 1, int(x1 / RES):int(x2 / RES) + 1]
                r[r == 0] = gnd
        for (x, y) in BAD_VIA_SPOTS:
            self.mark_novia(x, y, x, y, 0.9)
        x1, y1, x2, y2 = ANTENNA                     # fix of the review: no via under the antenna
        self.mark_novia(x1, y1, x2, y2, 0.35)
        self.guard()
        self.hard = {c: self.own[c].copy() for c in HALF}
        self.hardf = {c: memoryview(self.hard[c].reshape(-1)) for c in HALF}
        self.novia_hard = self.novia.copy()
        self.novia_hardf = memoryview(self.novia_hard.reshape(-1))

    def guard(self):
        """Cells near the GUARD nets' copper (outside the named parts' courtyards) belong to that net: no other track or via."""
        b = self.board
        for gnet, (dist, refs) in GUARD.items():
            nid = self.nid(gnet)
            courts = []
            for ref in refs:
                fp = b.FindFootprintByReference(ref)
                xs, ys = [], []
                for g in fp.GraphicalItems():
                    if g.GetLayer() == pcbnew.F_CrtYd:
                        bb = g.GetBoundingBox(); xs += [bb.GetLeft(), bb.GetRight()]; ys += [bb.GetTop(), bb.GetBottom()]
                courts.append((TO(min(xs)) - OX, TO(min(ys)) - OY, TO(max(xs)) - OX, TO(max(ys)) - OY))
            for t in b.GetTracks():
                if t.GetNetname() != gnet or t.Type() == pcbnew.PCB_VIA_T:
                    continue
                ax, ay = TO(t.GetStart().x) - OX, TO(t.GetStart().y) - OY
                bx, by = TO(t.GetEnd().x) - OX, TO(t.GetEnd().y) - OY
                wg = TO(t.GetWidth()) / 2
                l = F if t.GetLayer() == pcbnew.F_Cu else B
                for c, h in HALF.items():
                    r = dist + wg + h + EPS
                    i0, i1 = max(0, int((min(ax, bx) - r) / RES)), min(NX - 1, int((max(ax, bx) + r) / RES) + 1)
                    j0, j1 = max(0, int((min(ay, by) - r) / RES)), min(NY - 1, int((max(ay, by) + r) / RES) + 1)
                    X, Y = np.meshgrid(np.arange(i0, i1 + 1) * RES, np.arange(j0, j1 + 1) * RES)
                    dx, dy = bx - ax, by - ay
                    L2 = dx * dx + dy * dy or 1e-9
                    u = np.clip(((X - ax) * dx + (Y - ay) * dy) / L2, 0, 1)
                    d = np.hypot(X - ax - u * dx, Y - ay - u * dy)
                    m = d <= r
                    for (cx1, cy1, cx2, cy2) in courts:
                        m &= ~((X >= cx1) & (X <= cx2) & (Y >= cy1) & (Y <= cy2))
                    o = self.own[c][l, j0:j1 + 1, i0:i1 + 1]
                    o[m & (o == 0)] = nid
                    if c == 'via':
                        nv = self.novia[j0:j1 + 1, i0:i1 + 1]
                        nv[m] = 1

    def terminal_cells(self, pad, half):
        x1, y1, x2, y2 = pad['box']
        sx = min(half, max(0.0, (x2 - x1) / 2 - 0.03))
        sy = min(half, max(0.0, (y2 - y1) / 2 - 0.03))
        a, b = int(math.ceil((x1 + sx) / RES - 1e-6)), int(math.floor((x2 - sx) / RES + 1e-6))
        c, d = int(math.ceil((y1 + sy) / RES - 1e-6)), int(math.floor((y2 - sy) / RES + 1e-6))
        cells = set()
        for l in pad['layers']:
            for iy in range(c, d + 1):
                for ix in range(a, b + 1):
                    cells.add((l, iy, ix))
        if not cells:
            for l in pad['layers']:
                cells.add((l, int(round(pad['c'][1] / RES)), int(round(pad['c'][0] / RES))))
        return cells

    def groups_for(self, name):
        """Connected groups of a net: pads merged with any copper that touches them."""
        items = []
        for pad in self.pads.get(name, []):
            x1, y1, x2, y2 = pad['box']
            full = set()
            for l in pad['layers']:
                for iy in range(int(math.ceil(y1 / RES - 1e-6)), int(math.floor(y2 / RES + 1e-6)) + 1):
                    for ix in range(int(math.ceil(x1 / RES - 1e-6)), int(math.floor(x2 / RES + 1e-6)) + 1):
                        full.add((l, iy, ix))
            items.append((full, [pad], set()))
        for cells in self.manual.get(name, []):
            items.append((set(cells), [], set(cells)))
        parent = list(range(len(items)))

        def find(i):
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i
        seen = {}
        for i, it in enumerate(items):
            for c in it[0]:
                if c in seen:
                    parent[find(i)] = find(seen[c])
                else:
                    seen[c] = i
        out = {}
        for i, it in enumerate(items):
            g = out.setdefault(find(i), dict(pads=[], tcells=set()))
            g['pads'] += it[1]
            g['tcells'] |= it[2]
        return list(out.values())

    def gcells(self, g, cls):
        cells = set(g['tcells'])
        for pad in g['pads']:
            if cls == 'pwr' and narrow(pad):
                continue
            cells |= self.terminal_cells(pad, HALF[cls])
        return cells

    @staticmethod
    def on_plane(g):
        return any(c[0] == B for c in g['tcells']) or any(B in p['layers'] for p in g['pads'])

    # ---------------------------------------------------------- search
    def search(self, net, cls, src, tgt, ghost=False, to_plane=False, via_cost=VIA_COST):
        own, vown, costf, novia = self.flat[cls], self.flat['via'], self.costf, self.noviaf
        if ghost:        # ignore copper this router added; it can be ripped up
            hown, hv, hnovia = self.hardf[cls], self.hardf['via'], self.novia_hardf
        g, par, dirof, heap = {}, {}, {}, []
        for (l, iy, ix) in src:
            i = cidx(l, iy, ix)
            g[i] = 0.0
            heap.append((0.0, i))
        heapq.heapify(heap)
        pops = 0
        while heap:
            d, i = heapq.heappop(heap)
            if d > g.get(i, 1e18):
                continue
            if i in tgt or (to_plane and i >= PLANE):
                path = [i]
                while i in par:
                    i = par[i]
                    path.append(i)
                return path[::-1]
            pops += 1
            if pops > 2500000:
                return None
            l, rem = divmod(i, PLANE)
            iy, ix = divmod(rem, NX)
            di = dirof.get(i, -1)
            for m, (dx, dy, c) in enumerate(MOVES):
                x, y = ix + dx, iy + dy
                if x < 0 or y < 0 or x >= NX or y >= NY:
                    continue
                j = i + dy * NX + dx
                o = own[j]
                pen = 0.0
                if o != 0 and o != net and j not in tgt:
                    if not ghost:
                        continue
                    o = hown[j]
                    if o != 0 and o != net:
                        continue
                    pen = 12.0
                if dx and dy:
                    o1, o2 = own[i + dx], own[i + dy * NX]
                    if (o1 != 0 and o1 != net) or (o2 != 0 and o2 != net):
                        if not ghost:
                            continue
                        o1, o2 = hown[i + dx], hown[i + dy * NX]
                        if (o1 != 0 and o1 != net) or (o2 != 0 and o2 != net):
                            continue
                        pen = 12.0
                nd = d + c * costf[j] + pen
                if di != m and di >= 0:
                    nd += TURN
                v = vown[j]
                if v != 0 and v != net:
                    nd += TIGHT
                if nd < g.get(j, 1e18):
                    g[j] = nd
                    par[j] = i
                    dirof[j] = m
                    heapq.heappush(heap, (nd, j))
            # via
            j = i + PLANE if l == 0 else i - PLANE
            a, b2 = vown[i], vown[j]
            ok = (a == 0 or a == net) and (b2 == 0 or b2 == net) and not novia[rem]
            pen = 0.0
            if not ok and ghost:
                a, b2 = hv[i], hv[j]
                ok = (a == 0 or a == net) and (b2 == 0 or b2 == net) and not hnovia[rem]
                pen = 40.0
            if ok:
                o = own[j]
                if not (o == 0 or o == net or j in tgt) and ghost:
                    o = hown[j]
                    pen = 40.0
                if o == 0 or o == net or j in tgt:
                    nd = d + via_cost + pen
                    if nd < g.get(j, 1e18):
                        g[j] = nd
                        par[j] = i
                        dirof[j] = 8
                        heapq.heappush(heap, (nd, j))
        return None

    def find_path(self, net, cls, src, tgt, **kw):
        """search(), but never returning a path whose own two vias are closer than the via spacing."""
        saved = None
        for attempt in range(6):
            path = self.search(net, cls, src, tgt, **kw)
            if path is None:
                break
            vias = [cell(a) for a, b in zip(path, path[1:]) if abs(a - b) == PLANE]
            clash = [(p, q) for i, p in enumerate(vias) for q in vias[i + 1:]
                     if max(abs(p[1] - q[1]), abs(p[2] - q[2])) * RES < VIA_SPACING + 0.05]
            if not clash:
                break
            if saved is None:
                saved = self.novia.copy()
            for p, q in clash:
                self.mark_novia(q[2] * RES, q[1] * RES, q[2] * RES, q[1] * RES, VIA_SPACING + 0.05)
            path = None
        if saved is not None:
            self.novia[:] = saved
        return path

    # ---------------------------------------------------------- output
    def add_track(self, name, l, p1, p2, w):
        if abs(p1[0] - p2[0]) < 1e-6 and abs(p1[1] - p2[1]) < 1e-6:
            return
        t = pcbnew.PCB_TRACK(self.board)
        t.SetStart(pcbnew.VECTOR2I(MM(OX + p1[0]), MM(OY + p1[1])))
        t.SetEnd(pcbnew.VECTOR2I(MM(OX + p2[0]), MM(OY + p2[1])))
        t.SetWidth(MM(w)); t.SetLayer(LAYER[l]); t.SetNet(self.board.FindNet(name))
        self.board.Add(t)
        self.rtracks.setdefault(name, []).append(t)
        self.new_tracks += 1

    def add_via(self, name, x, y):
        v = pcbnew.PCB_VIA(self.board)
        v.SetPosition(pcbnew.VECTOR2I(MM(OX + x), MM(OY + y)))
        v.SetWidth(MM(VIA_D)); v.SetDrill(MM(VIA_DRILL))
        v.SetViaType(pcbnew.VIATYPE_THROUGH); v.SetLayerPair(pcbnew.F_Cu, pcbnew.B_Cu)
        v.SetNet(self.board.FindNet(name))
        self.board.Add(v)
        self.rtracks.setdefault(name, []).append(v)
        self.new_vias += 1

    def chamfer(self, pts, net, cls):
        """Replace each square corner with a 45 degree chamfer where the cut-across cells are free."""
        own = self.own[cls]

        def free(l, y, x):
            o = own[l, y, x]
            return o == 0 or o == net
        # split into straight runs
        runs, start = [], 0
        for k in range(1, len(pts)):
            a, b, c = pts[k - 1], pts[k], pts[k + 1] if k + 1 < len(pts) else None
            if c is None or a[0] != b[0] or b[0] != c[0] or (b[1] - a[1], b[2] - a[2]) != (c[1] - b[1], c[2] - b[2]):
                runs.append((start, k))
                start = k
        out = list(pts)
        cut = {}                      # corner index -> chamfer size
        for (s0, e0), (s1, e1) in zip(runs, runs[1:]):
            k = e0                    # corner cell index (== s1)
            a, b, c = pts[k - 1], pts[k], pts[k + 1]
            if a[0] != b[0] or b[0] != c[0]:
                continue
            din, dout = (b[1] - a[1], b[2] - a[2]), (c[1] - b[1], c[2] - b[2])
            if din[0] * dout[0] + din[1] * dout[1] != 0:
                continue
            n = min(CHAMFER, (e0 - s0) // 2 if s0 > 0 else (e0 - s0) - 1, (e1 - s1) // 2 if e1 < len(pts) - 1 else (e1 - s1) - 1)
            while n >= 2:
                diag = [(b[0], b[1] - (n - j) * din[0] + j * dout[0], b[2] - (n - j) * din[1] + j * dout[1]) for j in range(n + 1)]
                ok = all(free(*d) for d in diag)
                for p, q in zip(diag, diag[1:]):
                    ok = ok and free(p[0], p[1], q[2]) and free(p[0], q[1], p[2])
                if ok:
                    cut[k] = diag
                    break
                n -= 1
        if not cut:
            return pts
        res, k = [], 0
        while k < len(pts):
            hit = next((c for c in cut if c - (len(cut[c]) - 1) == k), None)
            if hit is not None:
                res += cut[hit]
                k = hit + len(cut[hit])
            else:
                res.append(pts[k])
                k += 1
        return res

    def commit(self, name, cls, path, padcell):
        net, w = self.nid(name), WIDTH[cls]
        pts = self.chamfer([cell(i) for i in path], net, cls)
        cells = set(pts)
        for c in cells:
            self.rcell[c] = net
        run = [pts[0]]
        for a, b2 in zip(pts, pts[1:]):
            if a[0] != b2[0]:
                self._emit(name, run, w)
                x, y = a[2] * RES, a[1] * RES
                self.add_via(name, x, y)
                self.viacells.add((F, a[1], a[2])); self.viacells.add((B, a[1], a[2]))
                self.mark_rect([F, B], x - VIA_D / 2, y - VIA_D / 2, x + VIA_D / 2, y + VIA_D / 2, net)
                self.mark_novia(x, y, x, y, VIA_SPACING)
                run = [b2]
            else:
                run.append(b2)
        self._emit(name, run, w)
        for a, b2 in zip(pts, pts[1:]):
            if a[0] == b2[0]:
                self.mark_seg(a[0], (a[2] * RES, a[1] * RES), (b2[2] * RES, b2[1] * RES), w, net)
        # tie each end to the centre of the pad it landed on
        for end in (pts[0], pts[-1]):
            pad = padcell.get(end)
            if pad is not None:
                self.add_track(name, end[0], (end[2] * RES, end[1] * RES), pad['c'], w)
        return cells

    def _emit(self, name, run, w):
        if len(run) < 2:
            return
        l, start, prev, d = run[0][0], run[0], run[0], None
        for p in run[1:]:
            nd = (p[2] - prev[2], p[1] - prev[1])
            if d is not None and nd != d:
                self.add_track(name, l, (start[2] * RES, start[1] * RES), (prev[2] * RES, prev[1] * RES), w)
                start = prev
            d = nd
            prev = p
        self.add_track(name, l, (start[2] * RES, start[1] * RES), (prev[2] * RES, prev[1] * RES), w)

    # ---------------------------------------------------------- nets
    def links(self, name, groups):
        """Yield the candidate links for the open groups of a net: (source group, class, source cells,
        target cell indices, pad lookup)."""
        base = 'pwr' if name in PWR_NETS else 'sig'
        order = sorted(groups, key=lambda g: len(g['tcells']) + len(g['pads']))
        for src in (order[:-1] if len(order) > 2 else order[:1]):
            cls = base
            if base == 'pwr' and not src['tcells'] and all(narrow(p) for p in src['pads']):
                cls = 'sig'
            for attempt in range(2):
                scells = self.gcells(src, cls)
                tgt, padcell = set(), {}
                for g in groups:
                    for pad in g['pads']:
                        if cls == 'pwr' and narrow(pad):
                            continue
                        for c in self.terminal_cells(pad, HALF[cls]):
                            padcell[c] = pad
                    if g is not src:
                        for c in self.gcells(g, cls):
                            tgt.add(cidx(*c))
                if scells and tgt:
                    break
                cls = 'sig'
            yield src, cls, scells, tgt, padcell

    def route_net(self, name):
        """Route one net. Nets listed in NET_AVOID pay heavily to enter their rectangles; FRONT_ONLY nets pay to use the back."""
        saved = []
        for (x1, y1, x2, y2) in NET_AVOID.get(name, ()):
            sl = (slice(None), slice(int(y1 / RES), int(y2 / RES) + 1), slice(int(x1 / RES), int(x2 / RES) + 1))
            saved.append((sl, self.cost[sl].copy()))
            self.cost[sl] += AVOID_COST
        for (x1, y1, x2, y2), allowed in FRONT_ZONES:
            if not any(name == a or name.startswith(a) for a in allowed):
                sl = (slice(F, F + 1), slice(int(y1 / RES), int(y2 / RES) + 1), slice(int(x1 / RES), int(x2 / RES) + 1))
                saved.append((sl, self.cost[sl].copy()))
                self.cost[sl] += AVOID_COST
        if name in FRONT_ONLY:
            sl = (slice(B, B + 1), slice(None), slice(None))
            saved.append((sl, self.cost[sl].copy()))
            self.cost[sl] += AVOID_COST
        elif name not in PWR_NETS and name not in LAST and name != 'GND':
            # fix of the review of the second layout: a signal net uses the back only for short crossings (the back
            # is the ground plane; a long back track cuts a slot in it)
            sl = (slice(B, B + 1), slice(None), slice(None))
            saved.append((sl, self.cost[sl].copy()))
            self.cost[sl] += SIGNAL_BACK_COST
        x1, y1, x2, y2 = ANTENNA
        sl = (slice(None), slice(int(y1 / RES), int(y2 / RES) + 1), slice(int(x1 / RES), int(x2 / RES) + 1))
        saved.append((sl, self.cost[sl].copy()))
        self.cost[sl] += ANTENNA_COST if name in ANTENNA_OK else ANTENNA_BLOCK
        for (x1, y1, x2, y2) in BACK_AVOID.get(name, ()):
            sl = (slice(B, B + 1), slice(int(y1 / RES), int(y2 / RES) + 1), slice(int(x1 / RES), int(x2 / RES) + 1))
            saved.append((sl, self.cost[sl].copy()))
            self.cost[sl] += AVOID_COST
        for other in PAIR_GAP.get(name, ()):
            if other not in self.netid:
                continue
            oid = self.netid[other]
            m = np.zeros((2, NY, NX), bool)
            for cells in self.manual.get(other, []) + [[c for c, n in self.rcell.items() if n == oid]]:
                for (l, iy, ix) in cells:
                    if 0 <= iy < NY and 0 <= ix < NX:
                        m[l, iy, ix] = True
            k = int(math.ceil((PAIR_MM + HALF['pwr']) / RES))
            d = m.copy()
            for _ in range(k):               # grow the other net's copper by k cells (square)
                g = d.copy()
                g[:, 1:, :] |= d[:, :-1, :]; g[:, :-1, :] |= d[:, 1:, :]
                g[:, :, 1:] |= d[:, :, :-1]; g[:, :, :-1] |= d[:, :, 1:]
                d = g
            saved.append(((slice(None), slice(None), slice(None)), self.cost.copy()))
            self.cost[d] += AVOID_COST
        try:
            return self._route_net(name)
        finally:
            for sl, old in reversed(saved):
                self.cost[sl] = old

    def _route_net(self, name):
        if name == 'GND':
            return self.route_gnd()
        net = self.nid(name)
        groups = self.groups_for(name)
        while len(groups) > 1:
            done = False
            for src, cls, scells, tgt, padcell in self.links(name, groups):
                path = self.find_path(net, cls, scells, tgt)
                if path is None:
                    continue
                cells = self.commit(name, cls, path, padcell)
                end = cell(path[-1])
                hit = next(g for g in groups if g is not src and end in self.gcells(g, cls))
                hit['tcells'] |= src['tcells'] | cells
                hit['pads'] += src['pads']
                groups.remove(src)
                done = True
                break
            if not done:
                return len(groups) - 1
        return 0

    def gnd_links(self, groups):
        joined = set()
        for g in groups:
            if self.on_plane(g):
                joined |= {cidx(*c) for c in g['tcells'] if c[0] == F}
        for g in sorted(groups, key=lambda g: len(g['pads'])):
            if self.on_plane(g):
                continue
            cls = 'sig' if any(narrow(p) for p in g['pads']) else 'pwr'
            padcell = {}
            for pad in g['pads']:
                for c in self.terminal_cells(pad, HALF[cls]):
                    padcell[c] = pad
            yield g, cls, self.gcells(g, cls), joined, padcell

    def route_gnd(self):
        """Give every ground pad a stub and a via to the back-side plane (or join a stub that has one)."""
        net = self.nid('GND')
        failed = 0
        while True:
            groups = self.groups_for('GND')
            todo = [x for x in self.gnd_links(groups)]
            progress = False
            for g, cls, scells, joined, padcell in todo:
                path = self.find_path(net, cls, scells, joined, to_plane=True, via_cost=GND_VIA_COST)
                if path is None:
                    continue
                cells = self.commit('GND', cls, path, padcell)
                self.manual.setdefault('GND', []).append(cells | scells)
                progress = True
                break
            if not progress:
                return len(todo)

    def open_count(self, name):
        groups = self.groups_for(name)
        if name == 'GND':
            return sum(1 for g in groups if not self.on_plane(g))
        return len(groups) - 1

    def blockers(self, name):
        """Nets whose routed copper stands in the way of the open links of this net."""
        net = self.nid(name)
        groups = self.groups_for(name)
        paths = []
        if name == 'GND':
            for g, cls, scells, joined, padcell in self.gnd_links(groups):
                paths.append(self.search(net, cls, scells, joined, ghost=True, to_plane=True, via_cost=GND_VIA_COST))
        else:
            for src, cls, scells, tgt, padcell in self.links(name, groups):
                paths.append(self.search(net, cls, scells, tgt, ghost=True))
        out = set()
        for path in paths:
            for i in (path or []):
                l, iy, ix = cell(i)
                for ll in (F, B):
                    for dy in range(-7, 8):
                        for dx in range(-7, 8):
                            k = (ll, iy + dy, ix + dx)
                            n = self.rcell.get(k)
                            if n and n != net and (ll == l or k in self.viacells):
                                out.add(self.netname[n])
        return out

    def order(self):
        names = [n for n in self.pads if (len(self.pads[n]) > 1 or n in self.manual) and n != 'GND']

        def key(n):
            ps = self.pads[n]
            xs = [p['c'][0] for p in ps]; ys = [p['c'][1] for p in ps]
            return (LAST.index(n) + 1 if n in LAST else 0, FIRST.index(n) if n in FIRST else len(FIRST), len(ps), max(xs) - min(xs) + max(ys) - min(ys))
        return ['GND'] + sorted(names, key=key)

    def route_all(self):
        fails = {}
        for n in self.order():
            t0 = time.time()
            f = self.route_net(n)
            if f:
                fails[n] = f
            if VERBOSE or f:
                print('  %-22s %5.1f s %s' % (n, time.time() - t0, ('open %d' % f) if f else ''), flush=True)
        return fails

    def open_all(self):
        out = {}
        for n in self.order():
            k = self.open_count(n)
            if k:
                out[n] = k
        return out

    # ---------------------------------------------------------- ground plane
    def hole_keepouts(self):
        """No copper pour within 3.5 mm of a mounting hole centre, on either side: a screw head or standoff then
        sits on bare board, not on mask over ground copper."""
        b = self.board
        if any(z.GetIsRuleArea() for z in b.Zones()):
            return
        for fp in b.GetFootprints():
            ref = fp.GetReference()
            if not (ref[0] == 'H' and ref[1:].isdigit()):
                continue
            c = fp.GetPosition()
            z = pcbnew.ZONE(b)
            z.SetIsRuleArea(True); z.SetDoNotAllowZoneFills(True); z.SetDoNotAllowTracks(False)
            z.SetDoNotAllowVias(False); z.SetDoNotAllowPads(False); z.SetDoNotAllowFootprints(False)
            ls = pcbnew.LSET(); ls.AddLayer(pcbnew.F_Cu); ls.AddLayer(pcbnew.B_Cu)
            z.SetLayerSet(ls); z.SetZoneName('Screw head ' + ref)
            o = z.Outline(); o.NewOutline()
            for k in range(24):
                a = 2 * math.pi * k / 24
                o.Append(int(c.x + MM(3.5) * math.cos(a)), int(c.y + MM(3.5) * math.sin(a)))
            b.Add(z)
        # rev O: no copper fill under the controller board's antenna, which reaches past its pin 1 end
        x1, y1, x2, y2 = ANTENNA
        z = pcbnew.ZONE(b)
        z.SetIsRuleArea(True); z.SetDoNotAllowZoneFills(True); z.SetDoNotAllowTracks(False)
        z.SetDoNotAllowVias(True); z.SetDoNotAllowPads(False); z.SetDoNotAllowFootprints(False)     # review fix: no vias
        ls = pcbnew.LSET(); ls.AddLayer(pcbnew.F_Cu); ls.AddLayer(pcbnew.B_Cu)
        z.SetLayerSet(ls); z.SetZoneName('Antenna of the controller board')
        o = z.Outline(); o.NewOutline()
        for x, y in ((x1, y1), (x2, y1), (x2, y2), (x1, y2)):
            o.Append(MM(OX + x), MM(OY + y))
        b.Add(z)

    def zones(self):
        b = self.board
        self.hole_keepouts()
        plane = None
        # two unbroken ground planes inside the board, and a ground fill on the back around its tracks
        for layer, name in ((pcbnew.B_Cu, 'Back ground plane'),):
            z = pcbnew.ZONE(b)
            z.SetLayer(layer); z.SetNet(b.FindNet('GND')); z.SetZoneName(name)
            o = z.Outline(); o.NewOutline()
            for x, y in ((XL + 0.5, 0.5), (XR - 0.5, 0.5), (XR - 0.5, H - 0.5), (XL + 0.5, H - 0.5)):
                o.Append(MM(OX + x), MM(OY + y))
            z.SetLocalClearance(MM(0.2)); z.SetMinThickness(MM(0.2))
            z.SetPadConnection(pcbnew.ZONE_CONNECTION_THERMAL)
            z.SetThermalReliefGap(MM(0.3)); z.SetThermalReliefSpokeWidth(MM(0.6))
            z.SetIslandRemovalMode(pcbnew.ISLAND_REMOVAL_MODE_ALWAYS)
            b.Add(z)
            plane = plane or z
        pcbnew.ZONE_FILLER(b).Fill(b.Zones())
        return plane

    def front_pour(self, plane):
        """Ground fill over the whole front, including between the emitter strings. Any patch of fill
        that tracks cut off from the rest is stitched to the back-side plane with vias about every
        6 mm, so no patch is left floating and no ragged gaps are left."""
        b = self.board
        gnd = b.FindNet('GND')
        z = pcbnew.ZONE(b)
        z.SetLayer(pcbnew.F_Cu); z.SetNet(gnd); z.SetZoneName('Front ground fill')
        o = z.Outline(); o.NewOutline()
        for x, y in ((XL + 0.5, 0.5), (XR - 0.5, 0.5), (XR - 0.5, H - 0.5), (XL + 0.5, H - 0.5)):
            o.Append(MM(OX + x), MM(OY + y))
        z.SetLocalClearance(MM(0.3)); z.SetMinThickness(MM(0.3))
        z.SetPadConnection(pcbnew.ZONE_CONNECTION_THERMAL)
        z.SetThermalReliefGap(MM(0.3)); z.SetThermalReliefSpokeWidth(MM(0.4))
        z.SetIslandRemovalMode(pcbnew.ISLAND_REMOVAL_MODE_NEVER)
        b.Add(z)
        pcbnew.ZONE_FILLER(b).Fill(b.Zones())
        polys = z.GetFilledPolysList(pcbnew.F_Cu)
        pplane = plane.GetFilledPolysList(GND_LAYER)
        main_b = max(range(pplane.OutlineCount()), key=lambda i: abs(pplane.Outline(i).Area()))
        anchors = [t.GetPosition() for t in b.GetTracks() if t.Type() == pcbnew.PCB_VIA_T and t.GetNetname() == 'GND']
        for fp in b.GetFootprints():
            for p in fp.Pads():
                if p.GetNetname() == 'GND':
                    anchors.append(p.GetPosition())
        RESERVE[0] = False
        m = Router(b)                 # obstacle maps of the finished board, strobe areas not reserved
        RESERVE[0] = True
        net = m.nid('GND')
        vown, own_b, novia = m.own['via'], m.own['sig'][B], m.novia
        added = 0
        for i in range(polys.OutlineCount()):
            ol = polys.Outline(i)
            cut_off = not any(polys.Contains(a, i) for a in anchors)
            bb = ol.BBox()
            in_strings = bb.GetLeft() > MM(OX + STRINGS[0]) and bb.GetRight() < MM(OX + STRINGS[2]) \
                and bb.GetTop() > MM(OY + STRINGS[1]) and bb.GetBottom() < MM(OY + STRINGS[3])
            if not (cut_off or in_strings) or abs(ol.Area()) < MM(1.5) * MM(1.5):
                continue
            spots = []
            y = bb.GetTop()
            while y <= bb.GetBottom():
                x = bb.GetLeft()
                while x <= bb.GetRight():
                    ix, iy = int(round((TO(x) - OX) / RES)), int(round((TO(y) - OY) / RES))
                    if 0 < ix < NX and 0 < iy < NY and not novia[iy, ix] \
                            and vown[F, iy, ix] in (0, net) and vown[B, iy, ix] in (0, net) and own_b[iy, ix] in (0, net):
                        pt = pcbnew.VECTOR2I(MM(OX + ix * RES), MM(OY + iy * RES))
                        ring = [pcbnew.VECTOR2I(pt.x + dx, pt.y + dy) for dx in (-MM(0.6), 0, MM(0.6)) for dy in (-MM(0.6), 0, MM(0.6))]
                        if all(polys.Contains(q, i) for q in ring) and pplane.Contains(pt, main_b):
                            if all(math.hypot(ix - sx, iy - sy) * RES >= 6.0 for sx, sy in spots):
                                spots.append((ix, iy))
                    x += MM(0.3)
                y += MM(0.3)
            for ix, iy in spots:
                self.add_via('GND', ix * RES, iy * RES)
                m.mark_novia(ix * RES, iy * RES, ix * RES, iy * RES, VIA_SPACING)
                added += 1
        # then tie the fill to the plane all over: a via wherever none is near, closer together
        # in the emitter block, where the fill only reaches the rest through gaps under parts
        have = [((TO(a.x) - OX), (TO(a.y) - OY)) for a in
                [t.GetPosition() for t in b.GetTracks() if t.Type() == pcbnew.PCB_VIA_T and t.GetNetname() == 'GND']]
        for block in (True, False):
            step = 0.5
            y = 1.5
            while y <= H - 1.5:
                x = XL + 1.5
                while x <= XR - 1.5:
                    inside = STRINGS_IN[0] < x < STRINGS_IN[2] and STRINGS_IN[1] < y < STRINGS_IN[3]
                    need = 4.0 if inside else 7.0
                    ix, iy = int(round(x / RES)), int(round(y / RES))
                    if inside == block and not novia[iy, ix] and vown[F, iy, ix] in (0, net) and vown[B, iy, ix] in (0, net) \
                            and own_b[iy, ix] in (0, net) and all(math.hypot(x - hx, y - hy) >= need for hx, hy in have):
                        pt = pcbnew.VECTOR2I(MM(OX + x), MM(OY + y))
                        ring = [pcbnew.VECTOR2I(pt.x + dx, pt.y + dy) for dx in (-MM(0.6), 0, MM(0.6)) for dy in (-MM(0.6), 0, MM(0.6))]
                        if all(polys.Contains(q) for q in ring) and pplane.Contains(pt, main_b):
                            self.add_via('GND', x, y)
                            m.mark_novia(x, y, x, y, VIA_SPACING)
                            have.append((x, y))
                            added += 1
                    x += step
                y += step
        z.SetIslandRemovalMode(pcbnew.ISLAND_REMOVAL_MODE_ALWAYS)
        pcbnew.ZONE_FILLER(b).Fill(b.Zones())
        return added


GND_LAYER = pcbnew.B_Cu       # rev O: the back ground plane, which the vias are checked against
BAD_VIA_SPOTS = []            # places where a ground via ended up cut off from the plane
VERBOSE = bool(os.environ.get('ROUTE_VERBOSE'))
RESERVE = [True]              # False while placing stitching vias, which may sit in the strobe-only areas


def ripup_loop(board, r, fails, t0):
    seen = set()
    last = None
    for it in range(40):
        if not fails:
            break
        name = sorted(fails, key=lambda n: (n in LAST, len(r.pads[n])))[it % len(fails)]
        rip = [n for n in r.blockers(name) if n not in NO_RIP]
        state = tuple(sorted(fails.items()))
        if state in seen:
            # rev O: two nets that keep taking each other's place: take up the blockers of both and of their blockers,
            # then route the open net first
            # every routed net with copper in the area of the open nets' pads (2 mm round them)
            local = [n for n in list(fails) + [last] if n and n not in LAST] or [n for n in list(fails) + [last] if n]
            # second layout: only the pads of the open pieces (not of the largest piece) of each net, so that an open
            # supply net does not take up the whole board
            opads = []
            for n in local:
                gs = sorted(r.groups_for(n), key=lambda g: len(g['pads']))
                opads += [p for g in (gs[:-1] if len(gs) > 1 else gs) for p in g['pads']]
            xs = [p['c'][0] for p in opads] or [p['c'][0] for n in local for p in r.pads.get(n, [])]
            ys = [p['c'][1] for p in opads] or [p['c'][1] for n in local for p in r.pads.get(n, [])]
            x1, x2, y1, y2 = (int((min(xs) - 2) / RES), int((max(xs) + 2) / RES), int((min(ys) - 2) / RES), int((max(ys) + 2) / RES))
            area = {r.netname[nid] for (l, iy, ix), nid in r.rcell.items() if x1 <= ix <= x2 and y1 <= iy <= y2}
            rip = sorted((area | set(rip)) - set(NO_RIP) - {name, 'GND'})
            print('  (same open nets as before: rip-up of every net in the area)', flush=True)
        seen.add(state)
        last = name
        if not rip:
            # nothing in the way any more (an earlier rip-up may have opened a path): try it as it stands
            r.route_net(name)
            r = Router(board)
            now = r.open_all()
            if now.get(name, 0) < fails[name]:
                fails = now
                print('  %s: routed once the way was clear -> open %s' % (name, fails or 'none'), flush=True)
                continue
            fails = now
            gs = sorted(r.groups_for(name), key=lambda g: len(g['pads']))
            print('  %s: blocked by fixed copper, cannot clear; open piece(s): %s' % (name, [
                [(p['ref'], p['num']) for p in g['pads']] for g in gs[:-1]]), flush=True)
            if all(not r.blockers(n) for n in fails):
                break
            continue
        for n in rip:
            for t in r.rtracks.get(n, []):
                board.Remove(t)
        r = Router(board)
        for n in [name] + [n for n in r.order() if n in rip]:
            r.route_net(n)
        r = Router(board)
        fails = r.open_all()
        print('  rip-up %d for %s: removed %s -> open %s  (%.0f s)' % (it + 1, name, sorted(rip), fails or 'none', time.time() - t0), flush=True)
    return r, fails


def cut_off_vias(board, zone):
    """Ground vias that are not on the main body of the back-side plane after filling."""
    polys = zone.GetFilledPolysList(GND_LAYER)
    n = polys.OutlineCount()
    if n == 0:
        return []
    main = max(range(n), key=lambda i: abs(polys.Outline(i).Area()))
    out = []
    for t in board.GetTracks():
        if t.Type() == pcbnew.PCB_VIA_T and t.GetNetname() == 'GND':
            if not polys.Contains(t.GetPosition(), main):
                out.append((TO(t.GetPosition().x) - OX, TO(t.GetPosition().y) - OY))
    return out


if __name__ == '__main__':
    import os
    if os.environ.get('PYTHONHASHSEED') != '0':      # fixed hashing, so the same inputs always give the same board
        os.environ['PYTHONHASHSEED'] = '0'
        os.execv(sys.executable, [sys.executable] + sys.argv)
    src, dst = sys.argv[1:3]
    t0 = time.time()
    board = pcbnew.LoadBoard(src)
    r = Router(board)
    fails = r.route_all()
    print('first pass: %d tracks, %d vias, %.0f s, open: %s' % (r.new_tracks, r.new_vias, time.time() - t0, fails or 'none'), flush=True)
    r, fails = ripup_loop(board, r, fails, t0)
    for attempt in range(8):
        zone = r.zones()
        bad = cut_off_vias(board, zone)
        if not bad or fails:
            break
        print('  %d ground via(s) cut off from the plane at %s: moving them' % (len(bad), [(round(x, 1), round(y, 1)) for x, y in bad]), flush=True)
        for zz in [q for q in board.Zones() if not q.GetIsRuleArea()]:
            board.Remove(zz)
        BAD_VIA_SPOTS.extend(bad)
        for t in r.rtracks.get('GND', []):
            board.Remove(t)
        r = Router(board)
        r.route_net('GND')
        r = Router(board)
        fails = r.open_all()
        r, fails = ripup_loop(board, r, fails, t0)
    n = r.front_pour(zone)
    print('front fill: %d stitching via(s) added' % n, flush=True)
    pcbnew.SaveBoard(dst, board)
    nt = sum(1 for t in board.GetTracks() if t.Type() != pcbnew.PCB_VIA_T)
    nv = sum(1 for t in board.GetTracks() if t.Type() == pcbnew.PCB_VIA_T)
    print('saved %s: %d track segments, %d vias, open links %d, ground vias off the plane %d, %.0f s'
          % (dst, nt, nv, sum(fails.values()), len(bad), time.time() - t0))
