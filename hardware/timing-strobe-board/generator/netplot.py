"""netplot.py <board> <out.png> <net> [<net> ...] : where the named nets run (front solid, back dashed), over part outlines."""
import sys, pcbnew
import matplotlib; matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle
b = pcbnew.LoadBoard(sys.argv[1]); mm = lambda v: v / 1e6 - 100
nets = sys.argv[3:]; col = ['#d00', '#06c', '#080', '#c0c', '#f80', '#088', '#840', '#555']
fig, ax = plt.subplots(figsize=(14, 14))
for fp in b.GetFootprints():
    bb = fp.GetBoundingBox(False, False)
    ax.add_patch(Rectangle((mm(bb.GetLeft()), mm(bb.GetTop())), bb.GetWidth() / 1e6, bb.GetHeight() / 1e6, fill=False, ec='#bbb', lw=0.5))
    if fp.GetReference()[0] in 'UJQA' or fp.GetReference().startswith('TP'):
        ax.text(mm(fp.GetPosition().x), mm(fp.GetPosition().y), fp.GetReference(), fontsize=5, color='#888', ha='center')
for t in b.GetTracks():
    n = t.GetNetname()
    if n not in nets: continue
    c = col[nets.index(n) % len(col)]
    s, e = t.GetStart(), t.GetEnd()
    if t.Type() == pcbnew.PCB_VIA_T:
        ax.plot([mm(s.x)], [mm(s.y)], 'o', color=c, ms=4)
    else:
        ax.plot([mm(s.x), mm(e.x)], [mm(s.y), mm(e.y)], color=c, lw=1.6, ls='-' if t.GetLayer() == pcbnew.F_Cu else ':')
for i, n in enumerate(nets):
    ax.text(1, 2 + 2.2 * i, n, color=col[i % len(col)], fontsize=9)
ax.set_xlim(0, 100); ax.set_ylim(100, 0); ax.set_aspect('equal'); ax.grid(alpha=0.2)
fig.savefig(sys.argv[2], dpi=110, bbox_inches='tight')
