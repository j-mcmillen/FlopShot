#!/usr/bin/env python3
"""FlopShot artwork for the silkscreen: wordmark, golf club and ball, as plain polygons.
Everything is built in millimetres with y pointing up; put() writes it onto a board layer.
Run on its own to preview:  python3 brand.py preview.png

This is the original source of the artwork. It needs the Montserrat font (SIL Open Font License), shapely and
fonttools. Rev O does not run it: logo.py places a copy of the finished shapes (art/flopshot-logo.json, taken from the
rev N board file), which needs no font. If you change the artwork here, make the board of rev N or a new board with it,
then run 'logo.py --extract' on that board file to update the copy."""
import math
from shapely.geometry import Polygon, LineString, Point, MultiPolygon
from shapely.ops import unary_union
from shapely import affinity

FONT = '/usr/share/fonts/truetype/google-fonts/ofl/montserrat/Montserrat-Italic[wght].ttf'
_font = {}


def _instance(weight):
    if weight not in _font:
        from fontTools.ttLib import TTFont
        from fontTools.varLib import instancer
        _font[weight] = instancer.instantiateVariableFont(TTFont(FONT), {'wght': weight})
    return _font[weight]


def text(s, cap, weight=800, track=0.0):
    """Outline text as one shape. cap = height of a capital letter in mm; origin at the baseline, left end."""
    from fontTools.pens.basePen import BasePen
    f = _instance(weight)
    gs, cmap, hmtx = f.getGlyphSet(), f.getBestCmap(), f['hmtx']
    k = cap / f['OS/2'].sCapHeight

    class Pen(BasePen):
        def __init__(self):
            super().__init__(gs); self.out = []; self.cur = None; self.pt = None
        def _moveTo(self, p):
            self.cur = [p]; self.pt = p
        def _lineTo(self, p):
            self.cur.append(p); self.pt = p
        def _curveToOne(self, a, b, c):
            p0 = self.pt
            for i in range(1, 13):
                t = i / 12.0; u = 1 - t
                self.cur.append((u**3*p0[0] + 3*u*u*t*a[0] + 3*u*t*t*b[0] + t**3*c[0],
                                 u**3*p0[1] + 3*u*u*t*a[1] + 3*u*t*t*b[1] + t**3*c[1]))
            self.pt = c
        def _closePath(self):
            if self.cur and len(self.cur) > 2:
                self.out.append(self.cur)
            self.cur = None
        _endPath = _closePath

    x, parts = 0.0, []
    for ch in s:
        name = cmap[ord(ch)]
        pen = Pen(); gs[name].draw(pen)
        polys = [Polygon(c).buffer(0) for c in pen.out]
        if polys:
            def signed(c):
                return sum(c[i][0]*c[(i+1) % len(c)][1] - c[(i+1) % len(c)][0]*c[i][1] for i in range(len(c)))
            sg = [signed(c) > 0 for c in pen.out]
            big = max(range(len(polys)), key=lambda i: polys[i].area)
            solid = unary_union([p for p, q in zip(polys, sg) if q == sg[big]])
            holes = [p for p, q in zip(polys, sg) if q != sg[big]]
            g = solid.difference(unary_union(holes)) if holes else solid
            parts.append(affinity.translate(affinity.scale(g, k, k, origin=(0, 0)), x, 0))
        x += hmtx[name][0] * k + track
    return unary_union(parts)


def stroke(pts, w):
    return LineString(pts).buffer(w / 2.0, cap_style=1, join_style=1)


def smooth(pts, r):
    """Round the corners of a polygon by r."""
    p = Polygon(pts)
    return p.buffer(-r, join_style=1).buffer(2 * r, join_style=1).buffer(-r, join_style=1)


def club(length=27.0, head=4.0, shaft=0.45, lie=62.0, grooves=4, line=0.2):
    """A wedge lying along +x: head at the left end standing up on its heel, grip at the right end.
    The shaft centre line is y = 0 and the heel is near x = 0."""
    L = head
    # head drawn face on: heel at the origin, toe along +x, top line towards +y
    out = smooth([(0.00, 0.10*L), (0.15*L, 0.0), (0.55*L, -0.05*L), (0.88*L, 0.01*L), (1.03*L, 0.14*L),
                  (1.09*L, 0.38*L), (1.06*L, 0.60*L), (0.95*L, 0.73*L), (0.80*L, 0.71*L), (0.06*L, 0.38*L),
                  (-0.03*L, 0.26*L)], 0.06*L)
    cut = [stroke([(0.26*L, (0.09 + 0.40*i/max(1, grooves-1))*L), (1.2*L, (0.09 + 0.40*i/max(1, grooves-1))*L)], line)
           for i in range(grooves)]
    face = out.buffer(-0.08*L).intersection(Polygon([(0.24*L, -L), (0.98*L, -L), (0.98*L, L), (0.24*L, L)]))
    out = out.difference(unary_union(cut).intersection(face))
    a = math.radians(180 - lie)                       # the shaft leaves the heel leaning away from the toe
    dx, dy = math.cos(a), math.sin(a)
    nx, ny = -dy, dx
    hx, hy = 0.04*L, 0.22*L                           # where the hosel meets the head
    def at(t, w):
        return (hx + dx*t + nx*w, hy + dy*t + ny*w)
    neck, grip0 = 0.62*L, length - 0.27*length
    hosel = Polygon([at(-0.1*L, -0.13*L), at(neck, -0.9*shaft), at(neck, 0.9*shaft), at(-0.05*L, 0.13*L)])
    tube = stroke([at(neck + 0.12*L, 0), at(grip0, 0)], shaft)
    ferrule = Polygon([at(neck + line, -0.75*shaft), at(neck + 0.12*L + shaft, -0.5*shaft),
                       at(neck + 0.12*L + shaft, 0.5*shaft), at(neck + line, 0.75*shaft)])
    grip = Polygon([at(grip0, -0.8*shaft), at(length, -1.3*shaft), at(length, 1.3*shaft),
                    at(grip0, 0.8*shaft)]).buffer(0.3*shaft, join_style=1)
    n = 5
    rib = [stroke([at(grip0 + (length - grip0)*(i + 1.0)/(n + 1) - 0.4*shaft, -3*shaft),
                   at(grip0 + (length - grip0)*(i + 1.0)/(n + 1) + 0.4*shaft, 3*shaft)], line) for i in range(n)]
    g = unary_union([out, hosel, ferrule, tube, grip.difference(unary_union(rib))])
    g = affinity.translate(g, -hx, -hy)
    g = affinity.rotate(g, -math.degrees(a), origin=(0, 0))      # shaft along +x, toe down-left
    return affinity.scale(g, 1, -1, origin=(0, 0))               # flip: toe up-left


def ball(r=1.0, line=0.2):
    b = Point(0, 0).buffer(r, 48)
    if r < 0.9:
        return b
    d = max(0.17, r * 0.12)
    if r < 2.0:
        pts = [(0, 0)] + [(0.55*r*math.cos(math.radians(45 + 90*i)), 0.55*r*math.sin(math.radians(45 + 90*i))) for i in range(4)]
    else:
        pts = [(0, 0)] + [(0.38*r*math.cos(math.radians(60*i)), 0.38*r*math.sin(math.radians(60*i))) for i in range(6)] \
            + [(0.70*r*math.cos(math.radians(15 + 30*i)), 0.70*r*math.sin(math.radians(15 + 30*i))) for i in range(12)]
        d = r * 0.085
    return b.difference(unary_union([Point(p).buffer(d, 16) for p in pts]))


def flight(p0, p1, apex, w=0.3, dash=0.9, gap=0.7, stop=1.4):
    """Dashed high lob from p0 up over apex height to p1 (quadratic curve); leaves `stop` clear at the far end."""
    cx = (p0[0] + p1[0]) / 2.0 + 0.05 * (p1[0] - p0[0])
    cy = 2 * apex - (p0[1] + p1[1]) / 2.0
    pts = []
    for i in range(201):
        t = i / 200.0; u = 1 - t
        pts.append((u*u*p0[0] + 2*u*t*cx + t*t*p1[0], u*u*p0[1] + 2*u*t*cy + t*t*p1[1]))
    path = LineString(pts)
    out, s = [], 0.0
    while s + dash < path.length - stop:
        seg = [path.interpolate(s + dash * j / 6.0) for j in range(7)]
        out.append(stroke([(q.x, q.y) for q in seg], w))
        s += dash + gap
    return unary_union(out)


def lockup(width=28.0, line=0.2):
    """Wordmark with the club as an underline and the ball lobbed over the top. Origin bottom left."""
    k = width / 28.0
    head, shaft = 4.7 * k, 0.5 * k
    c = club(length=width - 1.6 * k, head=head, shaft=shaft, grooves=4 if k < 1.6 else 6, line=line)
    cb = c.bounds
    word = text('FlopShot', 3.5 * k, 800)
    wb = word.bounds
    word = affinity.translate(word, 3.1 * k - wb[0], shaft / 2 + 0.5 * k - wb[1])
    wb = word.bounds
    r = 1.15 * k
    top = wb[3] + 0.9 * k
    bx, by = wb[2] - 1.6 * k, top + 1.0 * k
    arc = flight((cb[0] + 1.5 * k, cb[3] + 0.9 * k), (bx, by), top + 3.2 * k, w=max(line, 0.28 * k),
                 dash=0.95 * k, gap=0.7 * k, stop=r + 0.5 * k)
    g = unary_union([word, c, arc, affinity.translate(ball(r, line), bx, by)])
    b = g.bounds
    f = width / (b[2] - b[0])
    return affinity.scale(affinity.translate(g, -b[0], -b[1]), f, f, origin=(0, 0))


def polys(g):
    if g.is_empty:
        return []
    if isinstance(g, Polygon):
        return [g]
    return [p for p in g.geoms if isinstance(p, Polygon) and p.area > 1e-4]


def solid(p):
    """Cut a polygon with holes into pieces without holes (KiCad graphic polygons are plain outlines)."""
    if not p.interiors:
        return [p]
    cx = p.interiors[0].centroid.x
    b = p.bounds
    out = []
    for half in (Polygon([(b[0] - 1, b[1] - 1), (cx + 0.002, b[1] - 1), (cx + 0.002, b[3] + 1), (b[0] - 1, b[3] + 1)]),
                 Polygon([(cx - 0.002, b[1] - 1), (b[2] + 1, b[1] - 1), (b[2] + 1, b[3] + 1), (cx - 0.002, b[3] + 1)])):
        for q in polys(p.intersection(half)):
            out += solid(q)
    return out


def put(board, g, x, y, layer, mirror=False, ox=100.0, oy=100.0):
    """Draw shape g (mm, y up) with its bottom-left corner at board position (x, y_bottom). mirror for the back."""
    import pcbnew
    b = g.bounds
    n = 0
    for whole in polys(g):
        for p in solid(whole.simplify(0.005)):
            ps = pcbnew.SHAPE_POLY_SET()
            ps.NewOutline()
            for px, py in list(p.exterior.coords)[:-1]:
                fx = (b[2] - px) if mirror else (px - b[0])
                ps.Append(pcbnew.FromMM(ox + x + fx), pcbnew.FromMM(oy + y - (py - b[1])))
            s = pcbnew.PCB_SHAPE(board)
            s.SetShape(pcbnew.SHAPE_T_POLY)
            s.SetPolyShape(ps)
            s.SetFilled(True); s.SetWidth(0); s.SetLayer(layer)
            board.Add(s)
            n += 1
    return n


def preview(g, path, scale=40):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib.path import Path
    from matplotlib.patches import PathPatch
    b = g.bounds
    fig, ax = plt.subplots(figsize=((b[2]-b[0]+2)*scale/100, (b[3]-b[1]+2)*scale/100), dpi=100)
    ax.set_facecolor('#1f6b3a'); fig.patch.set_facecolor('#1f6b3a')
    for p in polys(g):
        v, c = [], []
        for r in [p.exterior] + list(p.interiors):
            xy = list(r.coords)
            v += xy; c += [Path.MOVETO] + [Path.LINETO] * (len(xy) - 2) + [Path.CLOSEPOLY]
        ax.add_patch(PathPatch(Path(v, c), fc='white', ec='none'))
    ax.set_xlim(b[0]-1, b[2]+1); ax.set_ylim(b[1]-1, b[3]+1); ax.set_aspect('equal'); ax.axis('off')
    fig.savefig(path, dpi=100, bbox_inches='tight', pad_inches=0)


if __name__ == '__main__':
    import sys
    g = lockup(28.0)
    print('size %.1f x %.1f mm' % (g.bounds[2], g.bounds[3]))
    preview(g, sys.argv[1] if len(sys.argv) > 1 else 'lockup.png')


def polarity(line=0.2):
    """Barrel jack symbol, centre positive: minus on the left joined to the ring, plus on the right joined to the dot."""
    ring = [(0.95 * math.cos(math.radians(a)), 0.95 * math.sin(math.radians(a))) for a in range(55, 306, 5)]
    parts = [Point(0, 0).buffer(0.38, 24), stroke(ring, line), stroke([(0.3, 0), (2.1, 0)], line),
             stroke([(-0.95, 0), (-2.1, 0)], line),
             stroke([(2.6, 0), (3.5, 0)], line), stroke([(3.05, -0.45), (3.05, 0.45)], line),
             stroke([(-2.6, 0), (-3.5, 0)], line)]
    return unary_union(parts)


def warning(h=2.8, line=0.24):
    """Caution triangle with an exclamation mark."""
    w = h * 1.12
    tri = Polygon([(-w / 2, 0), (w / 2, 0), (0, h)]).buffer(-0.3, join_style=1).buffer(0.3, join_style=1)
    ring = tri.difference(tri.buffer(-line, join_style=2))
    bar = Polygon([(-0.16, 0.38 * h), (0.16, 0.38 * h), (0.16, 0.66 * h), (-0.16, 0.66 * h)]).buffer(0.03)
    return unary_union([ring, bar, Point(0, 0.23 * h).buffer(0.18, 16)])


def arrow(w=1.6, h=1.0):
    """Solid arrow head pointing down."""
    return Polygon([(-w / 2, h), (w / 2, h), (0, 0)])
