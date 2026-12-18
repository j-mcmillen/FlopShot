#!/usr/bin/env python3
"""Build the K-LC2 radar daughterboard PCB: footprints from the netlist, placement, outline.
Usage: python pcbgen.py <netlist> <project_dir> <out.kicad_pcb>   (run with KiCad's Python: it needs pcbnew)
The project directory is where GolfSim.pretty lives. empty.kicad_pcb beside this script is the blank board it starts from.
Set KICAD_FOOTPRINT_DIR when KiCad's footprints are not in /usr/share/kicad/footprints.
All coordinates are millimetres from the board's top-left corner, front view, y down.

Floorplan:
  1. K-LC2 module (A1) in the top-left corner, back cover on the board, antenna face away from the board. Its pin row is
     at the bottom of its outline and runs along x: the 80 degree beam is in the plane of the pin row (rev N rule).
     Nothing taller than the module (6 mm) within 15 mm of it. The box header (8.8 mm) is at the far right.
  2. The module capacitors (C5 to C9) and the ground link R11 in one row under the pin row; the amplifier U2 under them:
     Q channel to the right of U2, I channel to the left, so that the two module outputs reach U2 without crossing.
  3. The converter U3 right of the amplifier, its analog pins toward the amplifier, its clock pins toward J1.
  4. The port header J1 at the right edge, the regulator U1 between the module and J1 (its legs toward J1 pin 1).
  5. Analog area (module pins, amplifier, converter inputs): no clock or data net on either layer; the back under it
     is ground only. Clocks run from J1 down the right side to the converter.
  6. Beginner rules: 0805 parts with about 1 mm or more between courtyards where there is room, all parts on the front."""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pcbnew
from sexp import parse
from outline import OX, OY, W, H, XL, XR, LAYERS, S as SCALE

MM = pcbnew.FromMM
STD = os.environ.get('KICAD_FOOTPRINT_DIR', '/usr/share/kicad/footprints')


def P(x, y):
    return pcbnew.VECTOR2I(MM(OX + x), MM(OY + y))


def find(n, k):
    return [x for x in n if isinstance(x, list) and x and str(x[0]) == k]


def read_netlist(path):
    t = parse(open(path, encoding='utf-8').read())
    comps = {}
    for c in find(find(t, 'components')[0], 'comp'):
        ref = str(find(c, 'ref')[0][1])
        comps[ref] = dict(value=str(find(c, 'value')[0][1]), fp=str(find(c, 'footprint')[0][1]),
                          uuid=str(find(c, 'tstamps')[0][1]))
    pins = {}
    for n in find(find(t, 'nets')[0], 'net'):
        name = str(find(n, 'name')[0][1])
        for x in find(n, 'node'):
            pins[(str(find(x, 'ref')[0][1]), str(find(x, 'pin')[0][1]))] = name
    return comps, pins


PLACE = {}       # ref: (x, y, rotation) of the footprint origin
PAIRS = {}       # ref: (cx, cy, first net, second net, vertical): a two-pad part, first net on the left (or on top)


def pair(ref, cx, cy, first, second, vertical=False):
    PAIRS[ref] = (cx, cy, first, second, vertical)


# ---------------------------------------------------------------- module (pad 1 = Q at the right end of the pin row)
X_Q, Y_PIN = 21.5, 26.5
PLACE['A1'] = (X_Q, Y_PIN, 180)
Y_ROW = 32.0                                     # module capacitors and the ground link, one row under the pin row
pair('C9', 9.0, Y_ROW, '/RAD_VCO', 'GND', True)
pair('R11', 13.88, Y_ROW, 'GND', '/RAD_REF', True)
pair('C8', 18.3, Y_ROW, '/RAD_I', 'GND', True)
pair('C6', 22.7, Y_ROW, '+5VA', 'GND', True)
pair('C7', 27.1, Y_ROW, '/RAD_Q', 'GND', True)
pair('C5', 31.5, Y_ROW, '+5VA', 'GND', True)
# ---------------------------------------------------------------- amplifier
PLACE['U2'] = (21.0, 46.0, 180)                  # left pins 5 to 8 (channel I), right pins 4 to 1 (channel Q)
Y_IN = 38.6
pair('C15', 15.6, Y_IN, '/RAD_I', '/RAD_IP', True)          # I: input capacitor, bias resistor
pair('R5', 11.2, Y_IN, '/RAD_VB', '/RAD_IP', True)
pair('C11', 26.4, Y_IN, '/RAD_Q', '/RAD_QP', True)          # Q
pair('R1', 30.8, Y_IN, '/RAD_VB', '/RAD_QP', True)
pair('R6', 11.6, 45.4, '/RAD_IA', '/RAD_IN')                 # I: feedback, gain leg, output resistor and capacitor
pair('C16', 11.6, 48.6, '/RAD_IA', '/RAD_IN')
pair('R7', 5.4, 44.2, '/RAD_IG', '/RAD_IN')
pair('C17', 2.6, 48.8, '/RAD_IG', '/RAD_REF', True)
pair('R8', 11.6, 52.2, '/RAD_IS', '/RAD_IA')
pair('C18', 11.6, 55.6, '/RAD_IS', '/ADC_R')
pair('R2', 30.4, 45.4, '/RAD_QN', '/RAD_QA')                 # Q
pair('C12', 30.4, 48.6, '/RAD_QN', '/RAD_QA')
pair('R3', 36.6, 44.2, '/RAD_QN', '/RAD_QG')
pair('C13', 40.2, 48.8, '/RAD_QG', '/RAD_REF', True)
pair('R4', 30.4, 52.2, '/RAD_QA', '/RAD_QS')
pair('C14', 30.4, 55.6, '/RAD_QS', '/ADC_L')
pair('R9', 5.2, 34.6, '+5VA', '/RAD_VB')                     # bias divider
pair('R10', 5.2, 38.0, '/RAD_VB', 'GND')
pair('C10', 5.6, 52.6, '/RAD_VB', 'GND')
pair('C19', 21.0, 53.6, '+5VA', 'GND')
PLACE.update({'TP4': (36.6, 52.4, 0), 'TP5': (8.6, 59.4, 0)})
# ---------------------------------------------------------------- converter (analog pins left, clock pins right)
PLACE['U3'] = (54.0, 47.0, 90)
pair('C20', 46.2, 54.4, '/ADC_VREF', 'GND', True)
pair('C22', 50.6, 54.4, '+5VA', 'GND', True)
pair('C24', 55.0, 54.4, '+3V3', 'GND', True)
pair('C21', 45.6, 59.0, '/ADC_VREF', 'GND')
pair('C23', 51.0, 59.0, '+5VA', 'GND')
pair('C25', 56.4, 59.0, '+3V3', 'GND')
pair('R12', 60.6, 42.4, '/ADC_DOUT', '/DATA')
PLACE['TP3'] = (61.6, 56.0, 0)
# ---------------------------------------------------------------- port header, supply, identification memory
PLACE['J1'] = (66.6, 8.0, 0)                                 # pin 1 at (66.6, 8.0); odd pins (key slot side) at the left
PLACE['U1'] = (49.0, 10.0, 180)                              # legs to the right: pin 3 (VO) above pin 1 (VI)
TAB_VIAS = [(43.5, 7.6), (43.5, 10.0), (43.5, 12.4), (45.6, 6.2), (47.8, 6.2), (45.6, 13.8), (47.8, 13.8)]   # round the tab of U1
pair('C1', 59.4, 4.6, '/+15V_EXP', 'GND', True)                # at J1 pin 1: the capacitance of +15V_EXP
pair('R14', 59.4, 12.6, '/+15V_EXP', '/U1_IN', True)        # 2512 position: 0 ohm, or 68 ohm 2 W to take heat off U1
pair('C2', 54.6, 15.6, '/U1_IN', 'GND')                      # at U1 pin 1 (VI)
pair('C3', 44.0, 18.0, '+5VA', 'GND')
pair('C4', 50.0, 18.0, '+5VA', 'GND')
pair('R13', 38.4, 21.6, '+5VA', '/LED_A', True)
pair('D1', 38.4, 26.6, '/LED_A', 'GND', True)
PLACE.update({'TP1': (58.6, 21.0, 0), 'TP2': (44.4, 23.0, 0), 'TP6': (51.4, 24.6, 0)})
PLACE['U4'] = (69.6, 36.4, 0)
pair('C26', 69.6, 42.6, '+3V3', 'GND')
# spread the tables (written for 76 x 62 mm) over the board; the vias round the tab of U1 move with U1
_u1 = PLACE['U1']
TAB_VIAS = [(_u1[0] * SCALE + x - _u1[0], _u1[1] * SCALE + y - _u1[1]) for x, y in TAB_VIAS]
PLACE = {r: (x * SCALE, y * SCALE, a) for r, (x, y, a) in PLACE.items()}
PAIRS = {r: (x * SCALE, y * SCALE, f, s, v) for r, (x, y, f, s, v) in PAIRS.items()}
# ---------------------------------------------------------------- mechanical
PLACE.update({'H1': (3.6, H - 3.6, 0), 'H2': (W - 3.6, H - 3.6, 0), 'H3': (34.0 * SCALE, 4.0, 0),
              'FID1': (36.0 * SCALE, 30.6 * SCALE, 0), 'FID2': (W - 2.6, 48.0 * SCALE, 0), 'FID3': (2.0, 29.6 * SCALE, 0)})


class Builder:
    def __init__(self, netlist, projdir, template):
        self.comps, self.pins = read_netlist(netlist)
        self.projdir = projdir
        self.board = pcbnew.LoadBoard(template)
        self.board.SetCopperLayerCount(LAYERS)
        self.board.GetDesignSettings().SetBoardThickness(pcbnew.FromMM(1.6))
        self.nets = {}
        self.fps = {}

    def net(self, name):
        if name not in self.nets:
            ni = pcbnew.NETINFO_ITEM(self.board, name)
            self.board.Add(ni)
            self.nets[name] = ni
        return self.nets[name]

    def load(self, ref):
        c = self.comps[ref]
        lib, name = c['fp'].split(':')
        path = os.path.join(self.projdir, lib + '.pretty') if lib == 'GolfSim' else os.path.join(STD, lib + '.pretty')
        fp = pcbnew.FootprintLoad(path, name)
        if fp is None:
            raise SystemExit('footprint not found: %s' % c['fp'])
        fp.SetFPID(pcbnew.LIB_ID(lib, name))
        fp.SetReference(ref)
        fp.SetValue(c['value'])
        fp.SetPath(pcbnew.KIID_PATH('/' + c['uuid']))
        self.board.Add(fp)
        for pad in fp.Pads():
            nm = self.pins.get((ref, pad.GetNumber()))
            if nm:
                pad.SetNet(self.net(nm))
        self.fps[ref] = fp
        return fp

    def sel(self, fp, s):
        pads = [p for p in fp.Pads() if (p.GetNetname() == s[1:] if s.startswith('@') else p.GetNumber() == s)]
        if not pads:
            raise KeyError('%s has no pad %s' % (fp.GetReference(), s))
        return pads

    def place_xy(self, ref, x, y, rot):
        fp = self.load(ref)
        fp.SetPosition(P(x, y))
        fp.SetOrientationDegrees(rot)

    def place_pair(self, ref, cx, cy, first, second, vertical):
        """A two-pad part centred at (cx, cy), the pad on net 'first' on the left (or on top when vertical)."""
        fp = self.load(ref)
        want = (0, -1) if vertical else (-1, 0)
        for rot in (0, 90, 180, 270):
            fp.SetOrientationDegrees(rot)
            fp.SetPosition(P(0, 0))
            a = self.sel(fp, '@' + first)[0].GetPosition()
            b = self.sel(fp, '@' + second)[0].GetPosition()
            dx, dy = a.x - b.x, a.y - b.y
            if (dx < 0 and abs(dy) < 1000) if want == (-1, 0) else (dy < 0 and abs(dx) < 1000):
                mx, my = (a.x + b.x) // 2, (a.y + b.y) // 2
                fp.SetPosition(pcbnew.VECTOR2I(MM(OX) + MM(OX + cx) - mx, MM(OY) + MM(OY + cy) - my))
                return
        raise ValueError('%s: no rotation puts %s %s of %s' % (ref, first, 'above' if vertical else 'left', second))

    def outline(self):
        pts = [(XL, 0), (XR, 0), (XR, H), (XL, H), (XL, 0)]
        for a, b in zip(pts, pts[1:]):
            s = pcbnew.PCB_SHAPE(self.board)
            s.SetShape(pcbnew.SHAPE_T_SEGMENT); s.SetStart(P(*a)); s.SetEnd(P(*b))
            s.SetLayer(pcbnew.Edge_Cuts); s.SetWidth(MM(0.1))
            self.board.Add(s)

    def build(self):
        for ref, (x, y, rot) in PLACE.items():
            self.place_xy(ref, x, y, rot)
        for ref, (cx, cy, a, b, v) in PAIRS.items():
            self.place_pair(ref, cx, cy, a, b, v)
        for pad in self.fps['J1'].Pads():               # 1.1 mm holes, as J14 and J15 of the main board
            pad.SetDrillSize(pcbnew.VECTOR2I(MM(1.1), MM(1.1)))
            pad.SetSize(pcbnew.VECTOR2I(MM(1.8), MM(1.8)))
        # U1: the tab (ground) is the heat path. Full connection to the ground fill (no thermal spokes) and vias to the back
        # plane round the tab, outside the pad, so that no via takes solder from the joint.
        for pad in self.fps['U1'].Pads():
            if pad.GetNumber() == '2':
                pad.SetLocalZoneConnection(pcbnew.ZONE_CONNECTION_FULL)
        for x, y in TAB_VIAS:
            v = pcbnew.PCB_VIA(self.board)
            v.SetPosition(P(x, y)); v.SetWidth(MM(0.8)); v.SetDrill(MM(0.4))
            v.SetViaType(pcbnew.VIATYPE_THROUGH); v.SetLayerPair(pcbnew.F_Cu, pcbnew.B_Cu)
            v.SetNet(self.net('GND')); v.SetLocked(True)
            self.board.Add(v)
        missing = sorted(set(self.comps) - set(self.fps))
        if missing:
            raise SystemExit('not placed: ' + ' '.join(missing))
        for ref, fp in self.fps.items():
            r = fp.Reference()
            r.SetTextSize(pcbnew.VECTOR2I(MM(1.0), MM(1.0))); r.SetTextThickness(MM(0.15))
            fp.Value().SetVisible(False)
        self.outline()
        return self.board


if __name__ == '__main__':
    netlist, projdir, out = sys.argv[1:4]
    b = Builder(netlist, projdir, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'empty.kicad_pcb'))
    board = b.build()
    pcbnew.SaveBoard(out, board)
    print('footprints', len(b.fps), 'nets', len(b.nets), 'tracks', len(board.GetTracks()))
