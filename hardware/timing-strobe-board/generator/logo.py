#!/usr/bin/env python3
"""FlopShot artwork (wordmark, golf club, ball) as plain polygons, without a font.

The original source of the artwork is brand.py: it draws the shapes from the Montserrat font (SIL Open Font License)
with shapely and fonttools. That font is not installed on every computer. This script uses a copy of the finished
shapes instead: art/flopshot-logo.json. The copy was taken from the rev N board file, which has the artwork that
brand.py made (the 54 mm lockup on the back, 47 polygons).

Coordinates in the data file: millimetres, origin at the top-left corner of the artwork, x to the right, y down,
as seen from the front (not mirrored).

Usage:
  python3 logo.py --extract <rev-N.kicad_pcb>      make art/flopshot-logo.json again from the rev N board (needs pcbnew)
  python3 logo.py --preview <out.png> [width_mm]    picture of the artwork (needs Pillow)
  python3 logo.py --kicad-mod <out.kicad_mod> [width_mm]   KiCad footprint with the artwork on F.SilkS (30 mm or more)
Minimum width 30 mm for print: at 30 mm the thinnest lines are 0.17 mm (the club face) and the dashes 0.24 mm. The only
narrower polygons are the slices of the ball, which touch each other and print as one disc. Below 30 mm the club face
lines become thinner than 0.15 mm, which a board maker may not print.
From another script:  logo.place(board, x, y, width, layer, mirror=False)   (needs pcbnew)."""
import json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, 'art', 'flopshot-logo.json')
# Where the artwork is in the rev N board file: the back lockup (layer B.SilkS, mirrored, 54 mm wide).
SOURCE_LAYER = 'B.SilkS'
SOURCE_BOX = (19.5, 73.5, 74.5, 93.5)       # board coordinates (mm from the board origin at 100, 100)


def load():
    with open(DATA, encoding='utf-8') as f:
        return json.load(f)


def scaled(width, mirror=False):
    """The polygons for an artwork 'width' mm wide; origin top-left, y down. mirror: for the back, seen from the back."""
    d = load()
    k = width / d['width']
    out = []
    for p in d['polygons']:
        out.append([((d['width'] - x) * k if mirror else x * k, y * k) for x, y in p])
    return out, d['width'] * k, d['height'] * k


def extract(pcb):
    """Read the back lockup of the rev N board and write the data file."""
    import pcbnew
    b = pcbnew.LoadBoard(pcb)
    lid = b.GetLayerID(SOURCE_LAYER)
    polys = []
    for d in b.GetDrawings():
        if d.GetClass() != 'PCB_SHAPE' or d.GetShape() != pcbnew.SHAPE_T_POLY or d.GetLayer() != lid:
            continue
        ps = d.GetPolyShape()
        for i in range(ps.OutlineCount()):
            o = ps.Outline(i)
            pts = [(pcbnew.ToMM(o.CPoint(j).x) - 100.0, pcbnew.ToMM(o.CPoint(j).y) - 100.0) for j in range(o.PointCount())]
            if all(SOURCE_BOX[0] <= x <= SOURCE_BOX[2] and SOURCE_BOX[1] <= y <= SOURCE_BOX[3] for x, y in pts):
                polys.append(pts)
    xs = [x for p in polys for x, _ in p]
    ys = [y for p in polys for _, y in p]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    # the back print is mirrored: turn it back to the front view
    out = [[(round(x1 - x, 4), round(y - y0, 4)) for x, y in p] for p in polys]
    d = {'name': 'FlopShot lockup: wordmark, wedge as underline, ball lobbed over the top',
         'source': 'rev N board file, layer %s, %d polygons, made by brand.py (Montserrat ExtraBold Italic, SIL Open Font License)'
                   % (SOURCE_LAYER, len(out)),
         'units': 'mm, origin top-left, y down, front view',
         'width': round(x1 - x0, 4), 'height': round(y1 - y0, 4), 'polygons': out}
    os.makedirs(os.path.dirname(DATA), exist_ok=True)
    with open(DATA, 'w', encoding='utf-8') as f:
        json.dump(d, f, indent=0)
    print('%d polygons, %.2f x %.2f mm -> %s' % (len(out), d['width'], d['height'], DATA))
    return d


def area(p):
    return abs(sum(p[i][0] * p[(i + 1) % len(p)][1] - p[(i + 1) % len(p)][0] * p[i][1] for i in range(len(p)))) / 2.0


def place(board, x, y, width, layer, mirror=False, ox=100.0, oy=100.0):
    """Draw the artwork with its top-left corner at board position (x, y). Returns (polygon count, (x1, y1, x2, y2))."""
    import pcbnew
    polys, w, h = scaled(width, mirror)
    for p in polys:
        ps = pcbnew.SHAPE_POLY_SET()
        ps.NewOutline()
        for px, py in p:
            ps.Append(pcbnew.FromMM(ox + x + px), pcbnew.FromMM(oy + y + py))
        s = pcbnew.PCB_SHAPE(board)
        s.SetShape(pcbnew.SHAPE_T_POLY)
        s.SetPolyShape(ps)
        s.SetFilled(True); s.SetWidth(0); s.SetLayer(layer)
        board.Add(s)
    return len(polys), (x, y, x + w, y + h)


def preview(path, width=54.0, px_per_mm=40):
    from PIL import Image, ImageDraw
    polys, w, h = scaled(width)
    m = 1.0
    img = Image.new('RGB', (int((w + 2 * m) * px_per_mm), int((h + 2 * m) * px_per_mm)), (31, 107, 58))
    dr = ImageDraw.Draw(img)
    for p in polys:
        dr.polygon([((x + m) * px_per_mm, (y + m) * px_per_mm) for x, y in p], fill=(255, 255, 255))
    img.save(path)
    print('%.2f x %.2f mm -> %s' % (w, h, path))


MIN_WIDTH = 30.0


def kicad_mod(path, width=30.0):
    polys, w, h = scaled(width)
    name = os.path.splitext(os.path.basename(path))[0]
    lines = ['(footprint "%s"' % name, '  (version 20241229)', '  (generator "logo.py")', '  (layer "F.Cu")',
             '  (descr "FlopShot artwork, %.1f mm wide. Made by generator/logo.py from art/flopshot-logo.json. '
             'Do not print it smaller than 30 mm (thin lines). Lettering: Montserrat (SIL Open Font License).")' % width,
             '  (attr board_only exclude_from_pos_files exclude_from_bom)',
             '  (property "Reference" "G***" (at 0 -1 0) (layer "F.SilkS") (hide yes) (effects (font (size 1 1) (thickness 0.15))))',
             '  (property "Value" "FlopShot_Logo" (at 0 %.2f 0) (layer "F.Fab") (hide yes) (effects (font (size 1 1) (thickness 0.15))))' % (h + 1)]
    for p in polys:       # origin of the footprint: the centre of the artwork
        pts = ' '.join('(xy %.4f %.4f)' % (x - w / 2, y - h / 2) for x, y in p)
        lines.append('  (fp_poly (pts %s) (stroke (width 0) (type solid)) (fill yes) (layer "F.SilkS"))' % pts)
    lines.append(')')
    with open(path, 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines) + '\n')
    print('%d polygons, %.2f x %.2f mm -> %s' % (len(polys), w, h, path))


if __name__ == '__main__':
    a = sys.argv[1:]
    if a[:1] == ['--extract']:
        extract(a[1])
    elif a[:1] == ['--preview']:
        preview(a[1], float(a[2]) if len(a) > 2 else 54.0)
    elif a[:1] == ['--kicad-mod']:
        w = float(a[2]) if len(a) > 2 else MIN_WIDTH
        if w < MIN_WIDTH:
            raise SystemExit('width %.1f mm is under the minimum of %.0f mm' % (w, MIN_WIDTH))
        kicad_mod(a[1], w)
    else:
        print(__doc__)
