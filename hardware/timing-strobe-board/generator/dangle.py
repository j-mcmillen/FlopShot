"""dangle.py <board in> <board out>: remove short track stubs that KiCad's own connectivity reports as dangling.
The router sometimes leaves a 0.1 mm stub with a free end. Only segments under 0.3 mm are removed."""
import sys, pcbnew
b = pcbnew.LoadBoard(sys.argv[1])
n = 0
for _ in range(5):
    b.BuildConnectivity()
    c = b.GetConnectivity()
    bad = [t for t in b.GetTracks() if t.Type() == pcbnew.PCB_TRACE_T and t.GetLength() < pcbnew.FromMM(0.3) and c.TestTrackEndpointDangling(t, True)]
    if not bad:
        break
    for t in bad:
        print('removed', t.GetNetname(), pcbnew.ToMM(t.GetStart().x), pcbnew.ToMM(t.GetStart().y), pcbnew.ToMM(t.GetLength()))
        b.Remove(t); n += 1
print('dangling stubs removed:', n)

# rev N: the hand-drawn crossings of the socket row (pcbgen.py, CROSSINGS) sit exactly between two pins, which is off the
# router's 0.1 mm grid. The router joins such a track somewhere along its length, up to 0.05 mm off its centre line.
# Trim each free end back to the last join and add a short link to the joining track's end, so every end is a true end.
import math
b.BuildConnectivity()
c = b.GetConnectivity()
m = 0
for t in [t for t in b.GetTracks() if t.Type() == pcbnew.PCB_TRACE_T and t.IsLocked() and c.TestTrackEndpointDangling(t, True)]:
    s, e = t.GetStart(), t.GetEnd()
    L = math.hypot(e.x - s.x, e.y - s.y)
    ux, uy = (e.x - s.x) / L, (e.y - s.y) / L
    joins = []                                   # (distance along the track, point) of every other end or via of the net that lies on it
    for o in b.GetTracks():
        if o is t or o.GetNetCode() != t.GetNetCode() or o.GetLayer() != t.GetLayer() and o.Type() != pcbnew.PCB_VIA_T:
            continue
        for q in ((o.GetStart(),) if o.Type() == pcbnew.PCB_VIA_T else (o.GetStart(), o.GetEnd())):
            a = (q.x - s.x) * ux + (q.y - s.y) * uy
            d = abs((q.x - s.x) * uy - (q.y - s.y) * ux)
            if -1000 <= a <= L + 1000 and d <= t.GetWidth() / 2:
                joins.append((a, q))
    for fp in b.GetFootprints():
        for pad in fp.Pads():
            if pad.GetNetCode() == t.GetNetCode():
                for a in (0.0, L):
                    if pad.HitTest(pcbnew.VECTOR2I(int(s.x + ux * a), int(s.y + uy * a))):
                        joins.append((a, None))
    if not joins:
        print('free end left on', t.GetNetname()); continue
    lo, hi = min(joins, key=lambda j: j[0]), max(joins, key=lambda j: j[0])
    if hi[0] - lo[0] < 1000:
        print('only one join on', t.GetNetname(), 'at', pcbnew.ToMM(s.x) - 100, pcbnew.ToMM(s.y) - 100); continue
    feet = [pcbnew.VECTOR2I(int(round(s.x + ux * a)), int(round(s.y + uy * a))) for a, q in (lo, hi)]
    t.SetStart(feet[0]); t.SetEnd(feet[1])
    for foot, (a, q) in zip(feet, (lo, hi)):
        if q is not None and abs(foot.x - q.x) + abs(foot.y - q.y) > 100:
            k = pcbnew.PCB_TRACK(b); k.SetStart(foot); k.SetEnd(pcbnew.VECTOR2I(q.x, q.y)); k.SetWidth(t.GetWidth()); k.SetLayer(t.GetLayer())
            k.SetNetCode(t.GetNetCode()); k.SetLocked(True); b.Add(k)
    m += 1
print('hand-drawn track ends trimmed to their joins:', m)
pcbnew.SaveBoard(sys.argv[2], b)
