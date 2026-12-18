#!/usr/bin/env python3
"""netlen.py <board> : length of each net on the front and on the back, and its number of vias."""
import sys, pcbnew
b = pcbnew.LoadBoard(sys.argv[1])
d = {}
for t in b.GetTracks():
    n = t.GetNetname()
    e = d.setdefault(n, [0.0, 0.0, 0])
    if t.Type() == pcbnew.PCB_VIA_T:
        e[2] += 1
    else:
        e[0 if t.GetLayer() == pcbnew.F_Cu else 1] += pcbnew.ToMM(t.GetLength())
for n, (f, bk, v) in sorted(d.items()):
    print('%-14s front %6.1f mm  back %5.1f mm  vias %d' % (n, f, bk, v))
