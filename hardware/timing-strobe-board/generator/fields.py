#!/usr/bin/env python3
"""fields.py <board.net> <board.kicad_pcb> : copy the schematic fields (LCSC, MPN, Notes) onto the footprints, hidden,
so that KiCad's schematic parity check finds the board and the schematic the same. Writes the board in place."""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pcbnew
from sexp import parse

f = lambda n, k: [x for x in n if isinstance(x, list) and x and str(x[0]) == k]
t = parse(open(sys.argv[1], encoding='utf-8').read())
want = {}
for c in f(f(t, 'components')[0], 'comp'):
    props = {str(f(p, 'name')[0][1]): (str(f(p, 'value')[0][1]) if f(p, 'value') else '') for p in f(c, 'property')}
    want[str(f(c, 'ref')[0][1])] = {k: v for k, v in props.items() if k in ('LCSC', 'MPN', 'Notes')}
b = pcbnew.LoadBoard(sys.argv[2])
n = 0
for fp in b.GetFootprints():
    for k, v in want.get(fp.GetReference(), {}).items():
        fp.SetField(k, v)
        fld = fp.GetField(k)
        fld.SetVisible(False)
        fld.SetLayer(pcbnew.F_Fab)
        n += 1
pcbnew.SaveBoard(sys.argv[2], b)
print('fields set:', n)
