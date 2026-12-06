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
pcbnew.SaveBoard(sys.argv[2], b)
