#!/usr/bin/env python3
"""Make the print files for the FlopShot enclosure v2 (issue #621).

Two 2020 aluminium rails, 400 mm long, one above the other, carry separate printed parts:
camera A mount, camera B mount, board plate, radar mount with a retainer and two feet.
Nothing is adjustable by design. Each part holds on both rails with M3 screws and T-nuts.

There is no eye guard (decision of the owner). Keep all eyes 100 mm or more from the emitters.
The positions of the board come from the KiCad file of revision N, through make_enclosure.py (v1).
This script writes only files with the name enclosure-v2-*.

Run:  python make_enclosure_v2.py [--render]
Millimetres. x = right as seen from the front (camera A), y = to the rear, z = up, ground is z = 0.
The front (toward the ball) is -y. For a right-handed player the target is at -x.
"""
from __future__ import annotations
import math, sys
from pathlib import Path
import numpy as np
import cadquery as cq
import make_enclosure as v1
from make_enclosure import box, cyl_y, fuse, compound

OUT = Path(__file__).resolve().parent
# ---- arrangement (decisions of issue #621, steps 1 to 4)
SPACING = 350.0            # between the optical centres
LENS_Z = 146.0             # optical centres and emitters above the floor (120 above a mat of 26)
TURN = {"A": -15.0, "B": +10.0}   # turn of the axis toward +x, degrees (A toward the target, B back toward the ball)
TILT_UP = 1.0
OPT_DEPTH = 21.5           # optical centre in front of the rear face of the camera board (from the calibrations)
RADAR_X, RADAR_Z = 120.0, 146.0
SOCKET_H = 8.5             # height of the plastic body of the female header, 2.54 mm. Measured by the owner
# ---- rails
RAIL, RAIL_L, RAIL_Z = 20.0, 400.0, {"upper": 112.0, "lower": 72.0}
M3_HOLE, M2_HOLE, M2_DEPTH = 3.8, 2.7, 8.0    # holes for inserts with an outside diameter of 4.2 mm (M3) and 3.0 mm (M2)
M3_CLEAR, HEAD_D, HEAD_H = 3.4, 7.0, 4.0     # head with washer
# ---- parts
PT = 5.0                   # plate thickness
Z0, Z1 = 60.0, 168.0
CAM_HALF_W, RIM_T, RIM_D = 25.0, 4.0, 16.0   # the outer edge is level with the end of the rails
CAM_Y = -14.0              # y of the centre of the rear face of the camera board
BOARD_HALF_W = 64.0
RAD_HALF_W = 30.0         # the edge of the radar mount touches the edge of the camera mount
PERF = (50.0, 70.0, 1.6)   # perfboard 5 x 7 cm
PERF_TOP = 168.0
RAD_HOLES = [(sx * 19.5, dz) for sx in (-1, 1) for dz in (-18.0, 16.0)]   # to drill in the perfboard, from the module centre
MOD, MOD_FIT, LIP = 25.0, 0.3, 1.0
FOOT_X, FOOT_HALF_W, FOOT_Y = 130.0, 25.0, (-90.0, 95.0)
FOV_H, FOV_V = 27.5, 17.5  # half angles with the lens distortion, rounded up
DZ = LENS_Z - v1.LENS_HEIGHT
up = lambda s: s.translate(cq.Vector(0, 0, DZ))


def cyl(p, d, r, l): return cq.Solid.makeCylinder(r, l, cq.Vector(*p), cq.Vector(*d))


def m3_insert_hole(x, z, y_tip, direction):
    """Hole for an M3 insert with a lead-in. It starts at y_tip and goes along direction (+1 or -1 in y)."""
    d = cq.Vector(0, direction, 0)
    return cq.Solid.makeCylinder(M3_HOLE / 2, v1.M3_INSERT_DEPTH, cq.Vector(x, y_tip, z), d).fuse(cq.Solid.makeCone(M3_HOLE / 2 + 0.6, M3_HOLE / 2, 0.6, cq.Vector(x, y_tip - 0.2 * direction, z), d))


def frame(c):
    """Rotation (columns: local x, y, z = optical axis) and origin of a camera."""
    a, u = math.radians(TURN[c]), math.radians(TILT_UP)
    f = np.array([math.sin(a) * math.cos(u), -math.cos(a) * math.cos(u), math.sin(u)])
    x = np.cross([0, 0, 1.0], f); x /= np.linalg.norm(x)
    R = np.column_stack([x, np.cross(f, x), f])
    ox = (1 if c == "A" else -1) * SPACING / 2 - OPT_DEPTH * f[0]
    return R, np.array([ox, CAM_Y, LENS_Z - OPT_DEPTH * f[2]])


def w(c, p): R, o = frame(c); return o + R @ np.asarray(p, float)


def pose(s, c):
    R, o = frame(c)
    return s.moved(cq.Location(cq.Plane(origin=tuple(o), xDir=tuple(R[:, 0]), normal=tuple(R[:, 2]))))


def rail_holes(xs, y0=-60.0, y1=30.0): return [cyl_y(x, z, y0, y1, M3_CLEAR) for x in xs for z in RAIL_Z.values()]


def tie_slots(xs, z=92.0): return [box((x - 1.5, x + 1.5), (-PT - 1, 1), (z - 4, z + 4)) for x in xs]


def cut(s, tools): return s.cut(*tools).clean()


MARK_H = 0.8               # height of the raised marks on the front faces


def mark(text, x, z, size):
    """Raised letter on the front face of a plate, readable from the front."""
    p = cq.Plane(origin=(x, -PT + 0.2, z), xDir=(1, 0, 0), normal=(0, -1, 0))
    return list(cq.Workplane(p).text(text, size, MARK_H + 0.2, font="Arial", kind="bold").val().Solids())


def arrow(x, z, sx, length=11.0):
    """Raised arrow on the front face that points to +x (sx = 1) or -x (sx = -1)."""
    h = length / 2
    pt = [(-h, -1.2), (0.5, -1.2), (0.5, -3.8), (h, 0), (0.5, 3.8), (0.5, 1.2), (-h, 1.2)]
    p = cq.Plane(origin=(x, -PT + 0.2, z), xDir=(1, 0, 0), normal=(0, -1, 0))
    return cq.Workplane(p).polyline([(sx * a, b) for a, b in pt]).close().extrude(MARK_H + 0.2).val()


def camera_mount(c):
    cx = (1 if c == "A" else -1) * SPACING / 2; ox = frame(c)[1][0]
    X = (cx - CAM_HALF_W, cx + CAM_HALF_W)
    body = [box(X, (-PT, 0), (Z0, Z1))] + [box(r, (-RIM_D, 0), (Z0, Z1)) for r in ((X[0], X[0] + RIM_T), (X[1] - RIM_T, X[1]))] + [box(X, (-RIM_D, 0), (124.0, 128.0))]
    boss = [pose(cq.Solid.makeCylinder(3.0, 40, cq.Vector(sx * 14, sy * 14, 0), cq.Vector(0, 0, -1)), c).intersect(box((X[0], X[1]), (-60, -0.01), (Z0, Z1))) for sx in (-1, 1) for sy in (-1, 1)]
    win = pose(fuse(cq.Solid.makeBox(21, 33, 60, cq.Vector(-11, -16.5, -60)), cq.Solid.makeBox(33, 20, 60, cq.Vector(-16.5, -10, -60))), c).intersect(box((X[0] + RIM_T, X[1] - RIM_T), (-60, 5), (128.0, Z1 - 3)))
    ins = [pose(cq.Solid.makeCylinder(M2_HOLE / 2, M2_DEPTH + 0.5, cq.Vector(sx * 14, sy * 14, .5), cq.Vector(0, 0, -1)), c) for sx in (-1, 1) for sy in (-1, 1)]
    clear = pose(cq.Solid.makeBox(32.8, 32.8, 40, cq.Vector(-16.4, -16.4, 0)), c)     # space of the camera board
    plug = pose(cq.Solid.makeBox(9.7, 7.1, 60, cq.Vector(-11.7, -17, -60)), c).intersect(box((X[0] + RIM_T, X[1] - RIM_T), (-60, 5), (128.0, Z1)))   # 1 mm free around the USB plug: a flat on one boss
    return cut(fuse(*body).cut(win).fuse(*boss, *mark(c, cx, 76.0, 17)), ins + [clear, plug] + rail_holes([cx - 13, cx + 13]) + tie_slots([cx - 5, cx + 5]))


def board_plate():
    X = (-BOARD_HALF_W, BOARD_HALF_W)
    s = fuse(box(X, (-PT, 0), (Z0, Z1)), *[up(q) for q in v1.board_posts()], *[up(q) for q in v1.board_pads()])
    # each letter is on the side of its camera, and the arrow points to it
    s = s.fuse(*mark("A", 57.5, 159.0, 11), *mark("B", -57.5, 159.0, 11), arrow(57.5, 149.0, 1), arrow(-57.5, 149.0, -1))
    t = [m3_insert_hole(x, z + DZ, v1.PCB_BACK_Y, 1) for x, z in v1.PCB_HOLES_XZ] + [up(v1.radar_relief_box())]
    t += rail_holes([-58.5, 58.5]) + tie_slots([-59.5, -53.5, 53.5, 59.5])
    t += [box((-30, 30), (-PT - 1, 1), (126.0, 154.0))]       # opening behind the emitters: cooling
    return cut(s, t)


def radar_mount():
    X = (RADAR_X - RAD_HALF_W, RADAR_X + RAD_HALF_W)
    s = box(X, (-PT, 0), (Z0, Z1)).fuse(*[cq.Solid.makeCone(5.0, 3.8, 8.0, cq.Vector(RADAR_X + dx, -PT, RADAR_Z + dz), cq.Vector(0, -1, 0)) for dx, dz in RAD_HOLES])
    return cut(s, [m3_insert_hole(RADAR_X + dx, RADAR_Z + dz, -PT - 8, 1) for dx, dz in RAD_HOLES] + rail_holes([RADAR_X - 20, RADAR_X + 20]) + tie_slots([RADAR_X - 5, RADAR_X + 5]))


PERF_Y = -PT - 8.0                                   # rear face of the perfboard
MOD_BACK = PERF_Y - PERF[2] - SOCKET_H - 2.5         # rear face of the 0.7 mm board of the module


def radar_retainer():
    c = RADAR_X, RADAR_Z; y0 = PERF_Y - PERF[2]; yf = MOD_BACK - 0.7
    o = MOD / 2 + 2.3; i = MOD / 2 + MOD_FIT; e = MOD / 2 - LIP
    sq = lambda h, ya, yb: box((c[0] - h, c[0] + h), (ya, yb), (c[1] - h, c[1] + h))
    s = fuse(box((c[0] - 24, c[0] + 24), (y0 - 3, y0), (c[1] - 22, c[1] + 20)), sq(o, yf - 1.0, y0))
    s = s.cut(sq(i, yf, y0 + 1), sq(e, yf - 2, y0 + 1))
    # a slot at the bottom for the wires and for air
    return cut(s, [cyl_y(c[0] + dx, c[1] + dz, -60, 0, M3_CLEAR) for dx, dz in RAD_HOLES] + [box((c[0] - 8, c[0] + 8), (y0 - 7, y0 + 1), (c[1] - 30, c[1] - 11))])


def foot(sx):
    c = sx * FOOT_X; X = (c - FOOT_HALF_W, c + FOOT_HALF_W); y0 = RAIL
    s = [box(X, FOOT_Y, (0, 5)), box(X, (y0, y0 + PT), (0, 124))]
    s += [v1.yz_prism(x, x + 4, [(y0 + PT - 1, 4), (FOOT_Y[1] - 4, 4), (FOOT_Y[1] - 4, 9), (y0 + PT - 1, 124)]) for x in (X[0], X[1] - 4)]
    s += [v1.yz_prism(c - 2, c + 2, [(y0 + 1, 4), (FOOT_Y[0] + 6, 4), (FOOT_Y[0] + 6, 8), (y0 + 1, 56)])]
    t = [cyl_y(c + dx, z, 0, 60, M3_CLEAR) for dx in (-13, 13) for z in RAIL_Z.values()]
    t += [box((c + dx - 4, c + dx + 4), (y - 1.5, y + 1.5), (-1, 6)) for dx in (0,) for y in (60, 72)]
    return cut(fuse(*s), t)


def end_stop(sx):
    """Cover for the two rail ends. The camera mount touches it, thus the position of the camera comes from the rail end."""
    e = RAIL_L / 2; bx = lambda a, b, y, z: box((min(sx * a, sx * b), max(sx * a, sx * b)), y, z)
    s = fuse(bx(e, e + 4, (-RIM_D, RAIL + PT), (62.0, 122.0)), bx(e - 14, e + 4, (RAIL, RAIL + PT), (62.0, 122.0)))
    return cut(s, [cyl_y(sx * (e - 7), z, 0, 60, M3_CLEAR) for z in RAIL_Z.values()])


GAP_RADAR = RADAR_X - RAD_HALF_W - BOARD_HALF_W                      # board plate to radar mount
GAP_CAMERA = SPACING / 2 - CAM_HALF_W - BOARD_HALF_W                 # board plate to the camera mount on the other side
GAUGE_PLAY = 0.5           # only on the long gauge: the length of the rails has a tolerance


def gauge(x0, length, text):
    """Assembly tool, not a part of the unit. The length sets the gap between two plates, the height sets the gap between the rails."""
    za, zb = RAIL_Z["lower"] + RAIL / 2 + 0.1, RAIL_Z["upper"] - RAIL / 2 - 0.1
    s = box((x0, x0 + length), (-14, 12), (za, zb)).cut(box((x0 + 3, x0 + length - 3), (-15, 9), (za + 3, zb - 3)))
    p = cq.Plane(origin=(x0 + length / 2, 9.2, (za + zb) / 2), xDir=(1, 0, 0), normal=(0, -1, 0))
    return s.fuse(*cq.Workplane(p).text(text, 10, 1.0, font="Arial", kind="bold").val().Solids()).clean()


def gauges():
    return {"gauge-short": gauge(BOARD_HALF_W, GAP_RADAR, f"{GAP_RADAR:.0f}"),
            "gauge-long": gauge(-BOARD_HALF_W - GAP_CAMERA + GAUGE_PLAY / 2, GAP_CAMERA - GAUGE_PLAY, f"CAMERA {GAP_CAMERA:.0f}")}


def rails(): return {f"rail {k}": box((-RAIL_L / 2, RAIL_L / 2), (0, RAIL), (z - RAIL / 2, z + RAIL / 2)) for k, z in RAIL_Z.items()}


def mockups():
    m = {f"board: {k}": up(s) for k, s in v1.make_mockups().items() if "cam" not in k.lower()}
    for c in "AB":
        m[f"camera {c}"] = pose(fuse(cq.Solid.makeBox(32, 32, 1.6, cq.Vector(-16, -16, 0)), cq.Solid.makeCylinder(7, 22.3)), c)
        m[f"camera {c} USB plug"] = pose(cq.Solid.makeBox(8.3, 3.3, 16, cq.Vector(-10.7, -14.44, -16)), c)
    m["perfboard"] = box((RADAR_X - PERF[0] / 2, RADAR_X + PERF[0] / 2), (PERF_Y - PERF[2], PERF_Y), (PERF_TOP - PERF[1], PERF_TOP))
    h = MOD / 2
    m["radar module"] = fuse(box((RADAR_X - h, RADAR_X + h), (MOD_BACK - .7, MOD_BACK), (RADAR_Z - h, RADAR_Z + h)), box((RADAR_X - 10.1, RADAR_X + 10.1), (MOD_BACK, MOD_BACK + 6), (RADAR_Z - 11.3, RADAR_Z + 8.9)))
    m["radar socket"] = box((RADAR_X - 6.5, RADAR_X + 6.5), (PERF_Y - PERF[2] - SOCKET_H, PERF_Y - PERF[2]), (RADAR_Z + 9.9, RADAR_Z + 12.4))
    m["radar cable plug on the board"] = up(box((29.5, 42), (-14.6 - 8.5 - 14, -14.6), (71.3, 73.9)))
    for n, xs in (("camera A", (162, 188)), ("camera B", (-188, -162)), ("radar", (100, 140)), ("board", (-58.5, 58.5))):
        m[f"screw heads {n}"] = compound([cyl_y(x, z, -PT - HEAD_H, -PT, HEAD_D) for x in xs for z in RAIL_Z.values()])
    return m


def parts():
    return {"camera-a-mount": camera_mount("A"), "camera-b-mount": camera_mount("B"), "board-plate": board_plate(), "radar-mount": radar_mount(),
            "radar-retainer": radar_retainer(), "foot-left": foot(-1), "foot-right": foot(1),
            "end-stop-a": end_stop(1), "end-stop-b": end_stop(-1)}


# --------------------------------------------------------------------------
# Test print: thin pieces that prove the fits before the long prints
# --------------------------------------------------------------------------
def test_parts():
    a = camera_mount("A").intersect(box((100, 250), (-60, 5), (102.0, 170.0)))          # camera, window and upper rail screws
    keep = [cyl_y(x, z + DZ, -30, 5, 13.0) for x, z in v1.PCB_HOLES_XZ]
    link = [box((-52, 52), (-3, 0), (154.0, 162.0)), box((-52, -40), (-3, 0), (60.0, 162.0)), box((40, 52), (-3, 0), (60.0, 162.0)), box((-52, 52), (-3, 0), (62.0, 74.0))]
    posts = [q.translate(cq.Vector(0, 2.0, DZ)) for q in v1.board_posts()]                # the board stands as on the real plate
    b = cut(fuse(*link, *posts), [m3_insert_hole(x, z + DZ, v1.PCB_BACK_Y + 2, 1) for x, z in v1.PCB_HOLES_XZ])
    r = radar_mount().intersect(box((90, 150), (-60, 5), (102.0, 168.0)))
    return {"test-camera-corner": a, "test-board-frame": b, "test-radar-top": r, "test-radar-retainer": radar_retainer()}


# direction that points up on the print bed, and the largest bridge that is accepted there
PRINT_UP = {"camera-a-mount": (0, -1, 0), "camera-b-mount": (0, -1, 0), "board-plate": (0, -1, 0), "radar-mount": (0, -1, 0), "radar-retainer": (0, -1, 0),
            "foot-left": (0, 0, 1), "foot-right": (0, 0, 1), "end-stop-a": (1, 0, 0), "end-stop-b": (-1, 0, 0), "gauge-short": (0, -1, 0), "gauge-long": (0, -1, 0), "test-camera-corner": (0, -1, 0), "test-board-frame": (0, -1, 0), "test-radar-top": (0, -1, 0), "test-radar-retainer": (0, -1, 0)}


def on_bed(s, d):
    o = (0, 0, 0)
    if d == (0, -1, 0): s = s.rotate(o, (1, 0, 0), -90.0)
    if d == (0, 1, 0): s = s.rotate(o, (1, 0, 0), 90.0)
    if d[0]: s = s.rotate(o, (0, 1, 0), 90.0 * d[0])       # the outer face of an end stop is on the bed
    b = s.BoundingBox(); return s.translate(cq.Vector(-(b.xmin + b.xmax) / 2, -(b.ymin + b.ymax) / 2, -b.zmin))


def mesh(s, tol=0.15):
    import trimesh
    v, f = s.tessellate(tol, 0.3); m = trimesh.Trimesh([p.toTuple() for p in v], f); m.merge_vertices(); return m


def outside_view(pts, o, R, hh, vv):
    """Smallest angle (deg) between the points and the edge of a view pyramid. Negative: a point is in the view."""
    q = (pts - o) @ R; f = q[:, 2] > 0.5
    if not f.any(): return 90.0
    h = np.degrees(np.arctan2(np.abs(q[f, 0]), q[f, 2])) - hh; v = np.degrees(np.arctan2(np.abs(q[f, 1]), q[f, 2])) - vv
    return float(np.maximum(h, v).min())


def main():
    import itertools, trimesh
    P, M, T, J = parts(), {**rails(), **mockups()}, test_parts(), gauges(); bad = 0
    def ck(ok, text):
        nonlocal bad; bad += not ok; print("PASS" if ok else "FAIL", text)
    for k, s in {**P, **T, **J}.items():
        m = on_bed(s, PRINT_UP[k]); q = mesh(m); b = m.BoundingBox()
        ck(s.isValid() and len(s.Solids()) == 1 and q.is_watertight and max(b.xlen, b.ylen) <= 246 and b.zlen < 250, f"{k}: one solid, watertight, {b.xlen:.0f} x {b.ylen:.0f} x {b.zlen:.0f} mm on the bed, {s.Volume()/1000:.0f} cm3")
        low = (q.face_normals[:, 2] < -math.cos(math.radians(40))) & (q.triangles_center[:, 2] > 0.3)
        if low.any(): print(f"     downward faces above the bed: {q.area_faces[low].sum():.0f} mm2")
    A = {**P, **M}; bb = {k: s.BoundingBox() for k, s in A.items()}
    ov = lambda a, b: a.xmin < b.xmax and b.xmin < a.xmax and a.ymin < b.ymax and b.ymin < a.ymax and a.zmin < b.zmax and b.zmin < a.zmax
    hits = []
    for a, b in itertools.combinations(A, 2):
        if a.startswith("board:") and (b.startswith("board:") or b.startswith("radar cable")): continue
        if ov(bb[a], bb[b]):
            v = A[a].intersect(A[b]).Volume()
            if v > 0.05: hits.append((a, b, round(v, 1)))
    ck(not hits, f"no part touches another part, the board, a plug or a screw head {hits}")
    for k, a, b in (("gauge-short", "board-plate", "radar-mount"), ("gauge-long", "board-plate", "camera-b-mount"), ("camera-a-mount", "radar-mount", "end-stop-a"), ("camera-b-mount", "end-stop-b", "rail upper")):
        s = {**A, **J}[k]; v = sum(s.intersect(o).Volume() for o in A.values() if o is not s); g = s.distance(A[a]), s.distance(A[b])
        ck(v < 0.05 and max(g) <= GAUGE_PLAY, f"{k} fits between {a} and {b}: gaps {g[0]:.2f} and {g[1]:.2f} mm, clash {v:.2f} mm3")
    for c in "AB":
        d = min(s.distance(M[f"camera {c} USB plug"]) for k, s in {**P, **rails()}.items())
        ck(d >= 0.9, f"camera {c}: {d:.1f} mm free around the USB plug and its wires")
    oc = {c: w(c, (0, 0, OPT_DEPTH)) for c in "AB"}
    ck(abs(np.linalg.norm(oc["A"] - oc["B"]) - SPACING) < 0.01 and abs(oc["A"][2] - LENS_Z) < 0.01 and abs(oc["A"][1] - oc["B"][1]) < 0.6, f"optical centres {oc['A'].round(2)} {oc['B'].round(2)}")
    pts = {k: trimesh.sample.sample_surface(mesh(s), 6000, seed=1)[0] for k, s in A.items()}
    for c in "AB":
        R = frame(c)[0]; g = {k: outside_view(p, oc[c], R, FOV_H, FOV_V) for k, p in pts.items() if not k.startswith(f"camera {c}")}; k = min(g, key=g.get)
        ck(g[k] > 2, f"camera {c}: nothing in the view, nearest is '{k}' at {g[k]:.1f} deg from its edge")
    R = np.array([[1, 0, 0], [0, 0, -1.0], [0, 1, 0]]); face = np.array([RADAR_X, MOD_BACK - 0.7, RADAR_Z])
    g = {k: outside_view(p, face, R, 40, 17) for k, p in pts.items() if k not in ("radar module", "radar-retainer")}; k = min(g, key=g.get)
    # more than 1 deg: a part that does not move gives no Doppler signal, and more taper takes light from the club
    ck(g[k] > 1, f"radar: nothing in the 80 x 34 deg beam, nearest is '{k}' at {g[k]:.1f} deg")
    E = [(x, z + DZ) for x, z in (v1.fp_xz(r) for r in v1.EMITTER_REFS)]; y0 = v1.PCB_FRONT_Y - 1.0
    for n, x, z in (("ball", 0, 47), ("driver, last image", -300, 146), ("lob wedge, high", -170, 380), ("club 150 mm before the ball", 150, 70), ("fixture", -130, 60)):
        n_ok = 0
        for ex, ez in E:
            line = cq.Solid.makeCylinder(0.5, 300, cq.Vector(ex, y0, ez), cq.Vector(x - ex, -704 - y0, z - ez))
            n_ok += all(line.intersect(o).Volume() < 0.001 for o in P.values())
        ck(n_ok == len(E), f"light to {n}: {n_ok} of {len(E)} emitters")
    for k, s in {**P, **T, **J}.items():
        cq.exporters.export(cq.Workplane(on_bed(s, PRINT_UP[k])), str(OUT / f"enclosure-v2-{k}.stl"), tolerance=0.03, angularTolerance=0.15)
        if k in P: cq.exporters.export(cq.Workplane(s), str(OUT / f"enclosure-v2-{k}.step"))
    asm = cq.Assembly()
    for k, s in A.items(): asm.add(s, name=k.replace(" ", "-").replace(":", ""))
    asm.save(str(OUT / "enclosure-v2-assembly.step"))
    if "--render" in sys.argv: render(A)
    print("failed checks:", bad); return bad


def render(A):
    import vtk
    from vtk.util.numpy_support import numpy_to_vtk
    col = lambda k: (.72, .74, .78) if k.startswith("rail ") else (.12, .5, .2) if "pcb_board" in k else (.15, .4, .8) if k.startswith("camera ") else (.85, .2, .15) if "radar module" in k else (.85, .65, .25) if "perf" in k or "socket" in k else (.55, .55, .55) if "screw" in k or "usb" in k or "plug" in k else (.25, .27, .3)
    ren = vtk.vtkRenderer(); ren.SetBackground(1, 1, 1); win = vtk.vtkRenderWindow(); win.SetOffScreenRendering(1); win.SetSize(1300, 850); win.SetMultiSamples(8); win.AddRenderer(ren); act = {}
    for k, s in A.items():
        if "envelope" in k or "leads" in k: continue
        v, f = s.tessellate(0.1, 0.2); pd = vtk.vtkPolyData(); p = vtk.vtkPoints(); [p.InsertNextPoint(*q.toTuple()) for q in v]; c = vtk.vtkCellArray()
        for t in f: c.InsertNextCell(3, t)
        pd.SetPoints(p); pd.SetPolys(c); n = vtk.vtkPolyDataNormals(); n.SetInputData(pd); n.SetFeatureAngle(30); mp = vtk.vtkPolyDataMapper(); mp.SetInputConnection(n.GetOutputPort()); a = vtk.vtkActor(); a.SetMapper(mp); a.GetProperty().SetColor(*col(k)); a.GetProperty().SetAmbient(.3); ren.AddActor(a); act[k] = a
    def shot(name, pos, hide=()):
        for k, a in act.items(): a.SetVisibility(k not in hide)
        cam = ren.GetActiveCamera(); cam.SetFocalPoint(0, 10, 92); cam.SetPosition(*pos); cam.SetViewUp(0, 0, 1); cam.SetViewAngle(24); ren.ResetCameraClippingRange(); win.Render()
        g = vtk.vtkWindowToImageFilter(); g.SetInput(win); g.ReadFrontBufferOff(); w_ = vtk.vtkPNGWriter(); w_.SetFileName(str(OUT / f"enclosure-v2-{name}.png")); w_.SetInputConnection(g.GetOutputPort()); w_.Write()
    shot("front-iso", (520, -880, 520)); shot("front", (0, -1150, 170)); shot("rear-iso", (-560, 860, 520))


if __name__ == "__main__":
    sys.exit(main())
