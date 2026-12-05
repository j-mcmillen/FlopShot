"""One-off helper for rev J: take each functional cluster as it was laid out on the rev H board and move it,
as a rigid group, to its place in the new floorplan. Prints literal placement tables for pcbgen.py.
Usage: python3 revJ/migrate.py pcb/final_revH.kicad_pcb pcb/placed_revH.kicad_pcb > revJ/tables.txt"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pcbnew
from clusters import CL

SM_DY = 30.04
MOVE = {            # cluster: transform of a point
    'MIC': lambda x, y: (x, y),
    'LIM': lambda x, y: (x - 21.0, y + 0.5),
    'SM': lambda x, y: (x, y + SM_DY),
    'AMP': lambda x, y: (x + 19.9, y - 27.6),
    'ADC': lambda x, y: (x + 18.4, y - 10.9),
    'REG': lambda x, y: (x + 80.1, y - 22.6),
    'PD': lambda x, y: (15.0 + (y - 30.0), 100.0 - x),       # quarter turn: the left edge becomes the bottom edge
    'CMP': lambda x, y: (x - 21.1, y + 22.8),
    'CAMA': lambda x, y: (x, y - 9.0),
    'CAMB': lambda x, y: (x - 1.8, y - 16.2),
}
SKIP = {'R102'}      # placed afresh
NOTE = {'MIC': 'onboard microphone, its amplifier and the trigger comparator', 'LIM': 'flash limiter logic',
        'SM': 'controller sockets and the parts at its pins', 'AMP': 'radar amplifier', 'ADC': 'radar converter',
        'REG': '5 V regulator for the radar', 'PD': 'USB-C power input, turned to face the bottom edge',
        'CMP': 'camera strobe comparator', 'CAMA': 'camera A buffer', 'CAMB': 'camera B buffer'}

b = pcbnew.LoadBoard(sys.argv[1])
fps = {f.GetReference(): f for f in b.GetFootprints()}
mm = lambda v: v / 1e6 - 100.0
f3 = lambda v: ('%.3f' % v).rstrip('0').rstrip('.') if '.' in '%.3f' % v else '%.3f' % v


def anchors(fp):
    pads = [(p.GetNumber(), mm(p.GetPosition().x), mm(p.GetPosition().y)) for p in fp.Pads() if p.GetNumber()]
    count = {}
    for n, _, _ in pads:
        count[n] = count.get(n, 0) + 1
    uniq = [q for q in pads if count[q[0]] == 1]
    if len(uniq) < 2:
        return None
    a = uniq[0]
    c = max(uniq[1:], key=lambda q: (q[1] - a[1]) ** 2 + (q[2] - a[2]) ** 2)
    return a, c


for name, T in MOVE.items():
    print('    # --- %s ---' % NOTE[name])
    for ref in CL[name]:
        if ref in SKIP:
            continue
        fp = fps[ref]
        an = anchors(fp)
        if an is None:
            x, y = T(mm(fp.GetPosition().x), mm(fp.GetPosition().y))
            print("    %-7s ('at', (%s, %s))," % ("'%s':" % ref, f3(x), f3(y)))
        else:
            (n1, x1, y1), (n2, x2, y2) = an
            a, c = T(x1, y1), T(x2, y2)
            print("    %-7s [('%s', (%s, %s)), ('%s', (%s, %s))]," % ("'%s':" % ref, n1, f3(a[0]), f3(a[1]), n2, f3(c[0]), f3(c[1])))

# hand-drawn copper that belongs to a moved cluster
p = pcbnew.LoadBoard(sys.argv[2])
def owner(net, x, y):
    if net in ('/CC1', '/CC2'): return 'PD'
    if net == '/RAD_5V': return 'ADC'
    if net == 'GND' and 12 < x < 16 and 61 < y < 67: return 'MIC'
    if net == 'GND' and 14 < x < 16 and 29 < y < 32: return 'PD'
    return None
print('HAND_TRACKS = [')
for t in p.GetTracks():
    if t.GetClass() == 'PCB_VIA': continue
    s, e = t.GetStart(), t.GetEnd()
    o = owner(t.GetNetname(), mm(s.x), mm(s.y))
    if o:
        a, c = MOVE[o](mm(s.x), mm(s.y)), MOVE[o](mm(e.x), mm(e.y))
        print("    ('%s', (%s, %s), (%s, %s), %s),   # %s" % (t.GetNetname(), f3(a[0]), f3(a[1]), f3(c[0]), f3(c[1]), f3(t.GetWidth() / 1e6), o))
print(']')
print('HAND_VIAS = [')
for t in p.GetTracks():
    if t.GetClass() != 'PCB_VIA': continue
    s = t.GetPosition()
    o = owner(t.GetNetname(), mm(s.x), mm(s.y))
    if o:
        a = MOVE[o](mm(s.x), mm(s.y))
        print("    ('%s', %s, %s, %s, %s),   # %s" % (t.GetNetname(), f3(a[0]), f3(a[1]), f3(t.GetWidth() / 1e6), f3(t.GetDrill() / 1e6), o))
print(']')
