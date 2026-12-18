"""compare.py <netlist.net> <board.kicad_pcb> : every schematic pin must be on the same net on the board, and the reverse.
Also checks footprint and value of every part."""
import sys, os, pcbnew
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sexp import parse
# rev O: parse the netlist as an s-expression (KiCad 10 writes one item per line; the rev N regular expressions did not match)
t = parse(open(sys.argv[1], encoding='utf-8').read())
f = lambda n, k: [x for x in n if isinstance(x, list) and x and str(x[0]) == k]
sch, comp = {}, {}
for c in f(f(t, 'components')[0], 'comp'):
    comp[str(f(c, 'ref')[0][1])] = (str(f(c, 'value')[0][1]), str(f(c, 'footprint')[0][1]))
for n in f(f(t, 'nets')[0], 'net'):
    name = str(f(n, 'name')[0][1])
    for x in f(n, 'node'):
        sch[(str(f(x, 'ref')[0][1]), str(f(x, 'pin')[0][1]))] = name
b = pcbnew.LoadBoard(sys.argv[2])
brd = {}; bad = 0
for fp in b.GetFootprints():
    ref = fp.GetReference()
    if ref in comp:
        v, f = comp[ref]
        if fp.GetValue() != v or str(fp.GetFPID().GetUniStringLibId()) != f:
            bad += 1; print('PART DIFFERS', ref, fp.GetValue(), v, fp.GetFPID().GetUniStringLibId(), f)
    for p in fp.Pads():
        if p.GetNumber():
            brd.setdefault((ref, p.GetNumber()), set()).add(p.GetNetname())
for k, net in sch.items():
    got = brd.get(k)
    if got is None: bad += 1; print('PIN MISSING ON BOARD', k, net)
    elif got != {net}: bad += 1; print('NET DIFFERS', k, 'schematic', net, 'board', got)
for k, nets in brd.items():
    if k not in sch and any(n and not n.startswith('unconnected') for n in nets):
        bad += 1; print('BOARD PAD NOT IN SCHEMATIC', k, nets)
missing = set(comp) - {fp.GetReference() for fp in b.GetFootprints()}
extra = {fp.GetReference() for fp in b.GetFootprints()} - set(comp)
print('schematic pins %d, parts %d, board footprints %d, parts missing %s, extra %s, differences %d' % (len(sch), len(comp), len(b.GetFootprints()), sorted(missing), sorted(extra), bad))
