"""compare.py <netlist.net> <board.kicad_pcb> : every schematic pin must be on the same net on the board, and the reverse.
Also checks footprint and value of every part."""
import sys, re, pcbnew
txt = open(sys.argv[1]).read()
sch = {}
for m in re.finditer(r'\(net \(code "?\d+"?\) \(name "([^"]*)"\)(.*?)(?=\(net \(code|\Z)', txt, re.S):
    for n in re.finditer(r'\(node \(ref "([^"]+)"\) \(pin "([^"]+)"\)', m.group(2)):
        sch[(n.group(1), n.group(2))] = m.group(1)
comp = {m.group(1): (m.group(2), m.group(3)) for m in re.finditer(r'\(comp \(ref "([^"]+)"\)\s*\(value "([^"]*)"\)\s*\(footprint "([^"]*)"\)', txt)}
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
