"""crop.py <board> <x1> <y1> <x2> <y2> <out.png> : front (red) and back (blue) copper of a region, pads labelled with ref.pad/net."""
import sys, pcbnew
import matplotlib; matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle, Circle
b = pcbnew.LoadBoard(sys.argv[1]); x1, y1, x2, y2 = map(float, sys.argv[2:6])
mm = lambda v: v / 1e6 - 100
fig, ax = plt.subplots(figsize=(16, 16 * (y2 - y1) / (x2 - x1)))
for t in b.GetTracks():
    s, e = t.GetStart(), t.GetEnd(); sx, sy, ex, ey = mm(s.x), mm(s.y), mm(e.x), mm(e.y)
    if max(sx, ex) < x1 - 1 or min(sx, ex) > x2 + 1 or max(sy, ey) < y1 - 1 or min(sy, ey) > y2 + 1: continue
    if t.Type() == pcbnew.PCB_VIA_T:
        ax.add_patch(Circle((sx, sy), 0.3, color='k', alpha=0.6)); ax.text(sx, sy, t.GetNetname()[-6:], fontsize=4, color='w', ha='center', va='center')
    else:
        f = t.GetLayer() == pcbnew.F_Cu
        ax.plot([sx, ex], [sy, ey], color='r' if f else 'b', lw=t.GetWidth() / 1e6 * 72 * 16 / (x2 - x1) / 1.0, alpha=0.55, solid_capstyle='round')
        if abs(ex - sx) + abs(ey - sy) > 1.2: ax.text((sx + ex) / 2, (sy + ey) / 2, t.GetNetname()[-8:], fontsize=4, color='k')
for fp in b.GetFootprints():
  for p in fp.Pads():
    c = p.GetPosition(); bb = p.GetBoundingBox(); px, py = mm(c.x), mm(c.y)
    if px < x1 - 1 or px > x2 + 1 or py < y1 - 1 or py > y2 + 1: continue
    w, h = bb.GetWidth() / 1e6, bb.GetHeight() / 1e6
    ax.add_patch(Rectangle((px - w / 2, py - h / 2), w, h, fill=False, ec='g', lw=1))
    ax.text(px, py, '%s.%s\n%s' % (fp.GetReference(), p.GetNumber(), p.GetNetname()[-8:]), fontsize=4.5, ha='center', va='center', color='darkgreen')
ax.set_xlim(x1, x2); ax.set_ylim(y2, y1); ax.set_aspect('equal'); ax.grid(True, lw=0.2)
fig.savefig(sys.argv[6], dpi=110, bbox_inches='tight')
