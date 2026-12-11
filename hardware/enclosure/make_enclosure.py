#!/usr/bin/env python3
"""Make the print files for the FlopShot enclosure v1 (open frame).

Three printed parts:
  1. Tower: base plate, upright wall, two gussets. The timing/strobe PCB
     screws to four bosses on the wall front.
  2. Camera bar, revision 2: a flanged plate that screws to the top of the
     wall front. It holds two Innomaker U20CAM-9281M cameras. Camera B is on
     the left as seen from the front, camera A on the right (so B is to the
     right of A when looking out of the lens, toward the target). The
     optical centres are 250 mm apart. The cameras are level and toed in so
     the optical axes cross on the centre plane, 600 mm in front of the
     centre of the baseline.
  3. Insert test coupon: one M3 and one M2 boss to test heat-set inserts.

Run:  python3 make_enclosure.py            (build, export, check)
      python3 make_enclosure.py --render   (also write PNG renders)
Needs: cadquery. VTK (comes with cadquery) for --render.

All dimensions are in millimetres. Coordinates are the assembled position:
x = right as seen from the front, y = to the rear, z = up, ground is z = 0.
The front of the unit faces -y (toward the ball).
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
import cadquery as cq

# --------------------------------------------------------------------------
# PARAMETERS
# --------------------------------------------------------------------------
# Heat-set insert holes
M3_INSERT_HOLE_D = 4.0    # hole for M3 heat-set insert
M2_INSERT_HOLE_D = 3.2    # hole for M2 heat-set insert
M3_INSERT_DEPTH = 10.0    # M3 hole depth in PCB bosses (from tip)
M3_LEAD_IN = 0.4          # chamfer at the mouth of the M3 hole
M2_INSERT_DEPTH = 5.5     # M2 hole depth in camera bosses (from tip)
BAR_INSERT_DEPTH = 6.5    # M3 hole depth in camera bar pads (from back face)

# Tower base plate
BASE_X = (-55.0, 55.0)
BASE_Y = (-35.0, 75.0)
BASE_T = 4.0              # thickness
BASE_CORNER_R = 4.0       # radius of the four vertical corner edges
BASE_HOLE_D = 4.5         # floor screw holes
BASE_HOLES = [(-47.0, -28.0), (47.0, -28.0), (-40.0, 66.0), (40.0, 66.0)]
TIE_SLOT_X = 8.0          # cable-tie slot size in x
TIE_SLOT_Y = 3.0          # cable-tie slot size in y
TIE_SLOTS = [(-20.0, 58.0), (20.0, 58.0), (-20.0, 66.0), (20.0, 66.0)]

# Tower wall (front face is y = 0)
WALL_T = 4.0
WALL_H = 151.0

# Gussets behind the wall
GUSSET_T = 4.0
GUSSET_PROFILE = [(4.0, 4.0), (75.0, 4.0), (75.0, 10.0), (4.0, 151.0)]  # (y, z)

# Timing/strobe PCB (not printed)
PCB_W = 99.0
PCB_H = 99.0
PCB_T = 1.6
PCB_STANDOFF = 8.0        # PCB back face is at y = -PCB_STANDOFF
PCB_BOTTOM_Z = 8.0        # bottom edge of the PCB
PCB_HOLES_PX = [(31.30, 5.00), (95.15, 39.90), (4.00, 95.00), (95.00, 95.00)]  # H1..H4, PCB coords, origin top-left
PCB_HOLE_D = 3.2          # PCB mounting hole (mock-up only)
PCB_PARTS_H = 18.0        # height of the component envelope in front of the PCB
RADAR_PINS_X = (-40.83, -30.67)
RADAR_PINS_Y = (-8.0, -3.4)
RADAR_PINS_Z = (80.4, 82.4)

# PCB bosses on the wall front (cone frustum)
PCB_BOSS_D_WALL = 11.0    # diameter at the wall
PCB_BOSS_D_TIP = 7.0      # diameter at the tip
WEB_T = 3.0               # print-support web thickness (x)
PCB_WEB_DROP_WALL = 11.5  # web bottom below boss centre, at the wall
PCB_WEB_DROP_TIP = 3.5    # web bottom below boss centre, at the tip

# PCB support pads (no screw)
PAD_D = 8.0
PAD_LEN = 7.8
PADS_XZ = [(43.5, 95.0), (-35.5, 93.0)]
PAD_WEB_DROP_WALL = 11.8
PAD_WEB_DROP_TIP = 4.0

# Camera bar screws: clearance holes in the wall, insert pads on the bar
BAR_SCREW_CLEAR_D = 3.4
BAR_SCREWS_XZ = [(-42.0, 120.0), (42.0, 120.0), (-42.0, 140.0), (42.0, 140.0)]

# Camera bar
BAR_X = (-150.0, 150.0)    # revision 2: longer for the 250 mm baseline
BAR_Z = (109.0, 151.0)
BAR_PLATE_T = 5.0         # plate y in [-BAR_PLATE_T, 0]
BAR_RIM_DEPTH = 14.0      # rim flanges y in [-BAR_RIM_DEPTH, 0]
BAR_RIM_T = 3.0           # rim flange thickness
BAR_PAD_D = 9.0           # insert pad diameter
BAR_PAD_LEN = 8.0         # insert pad length (y from 0 to -BAR_PAD_LEN)

# Cameras (Innomaker U20CAM-9281M)
CAM_BOARD = 32.0
CAM_BOARD_T = 1.6
CAM_HOLE_D = 2.1
CAM_HOLE_PITCH = 28.0     # holes on a square of this size
CAM_LENS_D = 14.0
CAM_LENS_TOP = 22.3       # local z of lens front
CAM_CONN_X = (-10.7, -2.4)
CAM_CONN_Y = (-14.44, -11.14)
CAM_CONN_Z = (-4.5, 0.0)

# Camera arrangement (camera geometry study, section 13)
BASELINE = 250.0          # distance between the two OPTICAL CENTRES (E1)
OPTICAL_CENTRE_DEPTH = 10.0  # optical centre is this far in front of the board back face,
                          # on the optical axis: local point (0, 0, 10) (first value, study 13.1)
# z of the optical centres. E4 asks for 100 mm above the mat: 130 mm above
# the ground is 100 mm above a mat 30 mm thick.
LENS_HEIGHT = 130.0
CAM_ORIGIN_Y = -13.0      # y of camera origins (board back face centre)
CONVERGE_DIST = 600.0     # axes cross this far in front of the centre of the baseline (E3)
PITCH = 0.0               # downward tilt, degrees; 0 = level cameras (E3)

CAM_BOSS_D = 6.0
CAM_BOSS_LEN = 30.0       # from local z = 0 back to local z = -CAM_BOSS_LEN (then clipped)
WIN_NARROW = 10.0         # plus-shaped window: half width of each arm
WIN_WIDE = 16.5           # plus-shaped window: half length of each arm

# Letters on the bar front
LETTER_DEPTH = 0.6
LETTER_FONT_SIZE = 13.5   # font size giving about 10 mm cap height
LETTER_X = 85.0           # "B" at x = -85, "A" at x = +85
LETTER_Z = 130.0
FONT_PATH = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"

# Insert test coupon
COUPON_X = 30.0
COUPON_Y = 14.0
COUPON_T = 3.0
COUPON_BOSS_H = 8.0
COUPON_M3_X = -7.5
COUPON_M2_X = 7.5

# Check values
TOWER_VOLUME = 158486.3   # tower must not change (mm^3)
BED = 256.0               # Bambu Lab P1S bed side (E10)
BED_MARGIN = 5.0          # margin at each edge of the bed (study 13.1)
BOARD_WALL_MIN = 1.0      # least clearance from a camera board corner to an end wall
# Camera image frame (X right, Y down, Z forward, looking out of the lens) in
# camera local coordinates. The local frame of this script has X to the left
# and Y up, so the image frame is the local frame turned 180 deg about Z.
IMAGE_X_LOCAL = (-1.0, 0.0, 0.0)

# Export
STL_TOL = 0.02
STL_ANG_TOL = 0.1
RENDER_W = 1400
RENDER_H = 1000

OUT_DIR = Path(__file__).resolve().parent

# --------------------------------------------------------------------------
# Derived values
# --------------------------------------------------------------------------
# toe of each camera toward the other (E3): 11.768 deg for 250 / 600
TOE = math.degrees(math.atan((BASELINE / 2) / CONVERGE_DIST))
PCB_HOLES_XZ = [(px - PCB_W / 2, PCB_BOTTOM_Z + PCB_H - py) for px, py in PCB_HOLES_PX]
PCB_BACK_Y = -PCB_STANDOFF
PCB_FRONT_Y = PCB_BACK_Y - PCB_T
CAM_HOLES = [(sx * CAM_HOLE_PITCH / 2, sy * CAM_HOLE_PITCH / 2) for sx in (-1, 1) for sy in (-1, 1)]
# E2: camera B must be on the +X side of camera A's image frame (to the right
# when looking out of the lens, toward the target). Looking out of the unit,
# right is -x. So B is at sx = -1 (left as seen from the front), A at sx = +1.
CAMS = {"A": +1, "B": -1}
BIG = 1000.0


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------
def box(x, y, z) -> cq.Solid:
    """Axis-aligned box from (min, max) ranges."""
    return cq.Solid.makeBox(x[1] - x[0], y[1] - y[0], z[1] - z[0], cq.Vector(x[0], y[0], z[0]))


def cyl_y(x, z, y0, y1, d) -> cq.Solid:
    """Cylinder with axis along y, from y0 to y1."""
    return cq.Solid.makeCylinder(d / 2, abs(y1 - y0), cq.Vector(x, y0, z),
                                 cq.Vector(0, 1 if y1 > y0 else -1, 0))


def yz_prism(x0, x1, pts) -> cq.Solid:
    """Prism from a (y, z) polygon, extruded from x0 to x1."""
    wp = cq.Workplane("YZ", origin=(x0, 0, 0)).polyline(pts).close().extrude(x1 - x0)
    return wp.val()


def fuse(*shapes) -> cq.Shape:
    out = shapes[0]
    for s in shapes[1:]:
        out = out.fuse(s)
    return out.clean()


def rot_matrix(sx: int) -> np.ndarray:
    """R = Rz(-sx*TOE) . Rx(PITCH) . Rx(90 deg)."""
    def rx(a):
        a = math.radians(a)
        return np.array([[1, 0, 0], [0, math.cos(a), -math.sin(a)], [0, math.sin(a), math.cos(a)]])

    def rz(a):
        a = math.radians(a)
        return np.array([[math.cos(a), -math.sin(a), 0], [math.sin(a), math.cos(a), 0], [0, 0, 1]])
    return rz(-sx * TOE) @ rx(PITCH) @ rx(90.0)


def optical_centre(sx: int) -> np.ndarray:
    """Optical centre OC of the camera on side sx (world)."""
    return np.array([sx * BASELINE / 2, OC_Y, LENS_HEIGHT])


def cam_origin(sx: int) -> np.ndarray:
    """Camera origin Pb (centre of the board back face): OC - R . (0, 0, OPTICAL_CENTRE_DEPTH)."""
    return optical_centre(sx) - rot_matrix(sx) @ np.array([0.0, 0.0, OPTICAL_CENTRE_DEPTH])


# y of the optical centres, chosen so that the y of Pb is CAM_ORIGIN_Y
# (the y component of R . (0, 0, d) is the same for both sides)
OC_Y = CAM_ORIGIN_Y + (rot_matrix(+1) @ np.array([0.0, 0.0, OPTICAL_CENTRE_DEPTH]))[1]


def pose(shape: cq.Shape, sx: int) -> cq.Shape:
    """Move a shape from camera local frame to world."""
    o = (0, 0, 0)
    s = shape.rotate(o, (1, 0, 0), 90.0)
    s = s.rotate(o, (1, 0, 0), PITCH)
    s = s.rotate(o, (0, 0, 1), -sx * TOE)
    return s.translate(cq.Vector(*cam_origin(sx)))


def to_world(sx: int, p) -> np.ndarray:
    return cam_origin(sx) + rot_matrix(sx) @ np.asarray(p, dtype=float)


def local_cyl(x, y, z0, z1, d) -> cq.Solid:
    """Cylinder along local Z from z0 to z1, in camera local frame."""
    return cq.Solid.makeCylinder(d / 2, abs(z1 - z0), cq.Vector(x, y, z0),
                                 cq.Vector(0, 0, 1 if z1 > z0 else -1))


def m3_insert_hole(x, z, y_tip, direction) -> cq.Shape:
    """M3 insert hole with lead-in chamfer. Tip face at y_tip; goes in along direction (+1/-1 in y)."""
    d = cq.Vector(0, direction, 0)
    hole = cq.Solid.makeCylinder(M3_INSERT_HOLE_D / 2, M3_INSERT_DEPTH, cq.Vector(x, y_tip, z), d)
    # chamfer cone starts a bit outside the tip so the cut is clean
    eps = 0.2
    r_out = M3_INSERT_HOLE_D / 2 + M3_LEAD_IN + eps
    cone = cq.Solid.makeCone(r_out, M3_INSERT_HOLE_D / 2, M3_LEAD_IN + eps,
                             cq.Vector(x, y_tip - direction * eps, z), d)
    return hole.fuse(cone)


# --------------------------------------------------------------------------
# Parts
# --------------------------------------------------------------------------
def make_tower() -> cq.Shape:
    base = (cq.Workplane("XY").box(BASE_X[1] - BASE_X[0], BASE_Y[1] - BASE_Y[0], BASE_T, centered=False)
            .translate((BASE_X[0], BASE_Y[0], 0)).edges("|Z").fillet(BASE_CORNER_R).val())
    wall = box(BASE_X, (0, WALL_T), (0, WALL_H))
    g1 = yz_prism(BASE_X[0], BASE_X[0] + GUSSET_T, GUSSET_PROFILE)
    g2 = yz_prism(BASE_X[1] - GUSSET_T, BASE_X[1], GUSSET_PROFILE)
    parts = [base, wall, g1, g2]

    # PCB bosses with support webs
    for x, z in PCB_HOLES_XZ:
        parts.append(cq.Solid.makeCone(PCB_BOSS_D_WALL / 2, PCB_BOSS_D_TIP / 2, PCB_STANDOFF,
                                       cq.Vector(x, 0, z), cq.Vector(0, -1, 0)))
        parts.append(yz_prism(x - WEB_T / 2, x + WEB_T / 2,
                              [(0, z - PCB_WEB_DROP_WALL), (0, z), (PCB_BACK_Y, z), (PCB_BACK_Y, z - PCB_WEB_DROP_TIP)]))
    # PCB support pads with webs
    for x, z in PADS_XZ:
        parts.append(cyl_y(x, z, 0, -PAD_LEN, PAD_D))
        parts.append(yz_prism(x - WEB_T / 2, x + WEB_T / 2,
                              [(0, z - PAD_WEB_DROP_WALL), (0, z), (-PAD_LEN, z), (-PAD_LEN, z - PAD_WEB_DROP_TIP)]))
    tower = fuse(*parts)

    # holes
    cuts = []
    for x, y in BASE_HOLES:
        cuts.append(cq.Solid.makeCylinder(BASE_HOLE_D / 2, BASE_T + 2, cq.Vector(x, y, -1)))
    for x, y in TIE_SLOTS:
        cuts.append(box((x - TIE_SLOT_X / 2, x + TIE_SLOT_X / 2), (y - TIE_SLOT_Y / 2, y + TIE_SLOT_Y / 2), (-1, BASE_T + 1)))
    for x, z in PCB_HOLES_XZ:
        cuts.append(m3_insert_hole(x, z, PCB_BACK_Y, +1))
    for x, z in BAR_SCREWS_XZ:
        cuts.append(cyl_y(x, z, -1, WALL_T + 1, BAR_SCREW_CLEAR_D))
    for c in cuts:
        tower = tower.cut(c)
    return tower.clean()


def make_letters() -> list[cq.Shape] | None:
    """Engraving tools for letters A and B, or None if text fails."""
    try:
        out = []
        for name, sx in CAMS.items():
            # XZ workplane: normal is -y, local x is +x, local y is +z, so text reads from the front
            wp = cq.Workplane("XZ", origin=(sx * LETTER_X, -BAR_PLATE_T + LETTER_DEPTH, LETTER_Z))
            kw = dict(halign="center", valign="center", combine=False)
            if Path(FONT_PATH).exists():
                kw["fontPath"] = FONT_PATH
            t = wp.text(name, LETTER_FONT_SIZE, 1.0, **kw).val()
            if t.Volume() <= 0:
                return None
            out.append(t)
        return out
    except Exception as e:  # noqa: BLE001
        print(f"NOTE: letters skipped ({e})")
        return None


def make_bar() -> tuple[cq.Shape, bool]:
    plate = box(BAR_X, (-BAR_PLATE_T, 0), BAR_Z)
    rim_y = (-BAR_RIM_DEPTH, 0)
    top = box(BAR_X, rim_y, (BAR_Z[1] - BAR_RIM_T, BAR_Z[1]))
    bot = box(BAR_X, rim_y, (BAR_Z[0], BAR_Z[0] + BAR_RIM_T))
    endl = box((BAR_X[0], BAR_X[0] + BAR_RIM_T), rim_y, BAR_Z)
    endr = box((BAR_X[1] - BAR_RIM_T, BAR_X[1]), rim_y, BAR_Z)
    pads = [cyl_y(x, z, 0, -BAR_PAD_LEN, BAR_PAD_D) for x, z in BAR_SCREWS_XZ]
    bar = fuse(plate, top, bot, endl, endr, *pads)

    # camera windows: cut before the bosses; keep them inside the rim
    inner = box((BAR_X[0] + BAR_RIM_T, BAR_X[1] - BAR_RIM_T), (-BIG, BIG),
                (BAR_Z[0] + BAR_RIM_T, BAR_Z[1] - BAR_RIM_T))
    for sx in CAMS.values():
        a = cq.Solid.makeBox(2 * WIN_NARROW, 2 * WIN_WIDE, 80, cq.Vector(-WIN_NARROW, -WIN_WIDE, -60))
        b = cq.Solid.makeBox(2 * WIN_WIDE, 2 * WIN_NARROW, 80, cq.Vector(-WIN_WIDE, -WIN_NARROW, -60))
        win = pose(a.fuse(b), sx).intersect(inner)
        bar = bar.cut(win)

    # camera bosses, clipped to y <= 0
    back = box((-BIG, BIG), (-BIG, 0), (-BIG, BIG))
    for sx in CAMS.values():
        for hx, hy in CAM_HOLES:
            boss = pose(local_cyl(hx, hy, 0, -CAM_BOSS_LEN, CAM_BOSS_D), sx).intersect(back)
            bar = bar.fuse(boss)
    bar = bar.clean()

    # holes
    for x, z in BAR_SCREWS_XZ:
        bar = bar.cut(cyl_y(x, z, 1, -BAR_INSERT_DEPTH, M3_INSERT_HOLE_D))
    for sx in CAMS.values():
        for hx, hy in CAM_HOLES:
            # starts 0.5 in front of the tip so the opening is clean
            bar = bar.cut(pose(local_cyl(hx, hy, 0.5, -M2_INSERT_DEPTH, M2_INSERT_HOLE_D), sx))

    letters = make_letters()
    if letters:
        for t in letters:
            bar = bar.cut(t)
    return bar.clean(), bool(letters)


def make_coupon() -> cq.Shape:
    plate = box((-COUPON_X / 2, COUPON_X / 2), (-COUPON_Y / 2, COUPON_Y / 2), (0, COUPON_T))
    tip = COUPON_T + COUPON_BOSS_H
    m3 = cq.Solid.makeCone(PCB_BOSS_D_WALL / 2, PCB_BOSS_D_TIP / 2, COUPON_BOSS_H,
                           cq.Vector(COUPON_M3_X, 0, COUPON_T), cq.Vector(0, 0, 1))
    m2 = cq.Solid.makeCylinder(CAM_BOSS_D / 2, COUPON_BOSS_H, cq.Vector(COUPON_M2_X, 0, COUPON_T))
    c = fuse(plate, m3, m2)
    # M3 hole with lead-in chamfer, going down from the tip
    d = cq.Vector(0, 0, -1)
    eps = 0.2
    h3 = cq.Solid.makeCylinder(M3_INSERT_HOLE_D / 2, M3_INSERT_DEPTH, cq.Vector(COUPON_M3_X, 0, tip), d)
    ch = cq.Solid.makeCone(M3_INSERT_HOLE_D / 2 + M3_LEAD_IN + eps, M3_INSERT_HOLE_D / 2, M3_LEAD_IN + eps,
                           cq.Vector(COUPON_M3_X, 0, tip + eps), d)
    h2 = cq.Solid.makeCylinder(M2_INSERT_HOLE_D / 2, M2_INSERT_DEPTH + 0.5, cq.Vector(COUPON_M2_X, 0, tip + 0.5), d)
    return c.cut(h3).cut(ch).cut(h2).clean()


# --------------------------------------------------------------------------
# Mock-ups (not printed)
# --------------------------------------------------------------------------
def make_mockups() -> dict[str, cq.Shape]:
    px = (-PCB_W / 2, PCB_W / 2)
    pz = (PCB_BOTTOM_Z, PCB_BOTTOM_Z + PCB_H)
    pcb = box(px, (PCB_FRONT_Y, PCB_BACK_Y), pz)
    for x, z in PCB_HOLES_XZ:
        pcb = pcb.cut(cyl_y(x, z, PCB_BACK_Y + 1, PCB_FRONT_Y - 1, PCB_HOLE_D))
    m = {
        "pcb_board": pcb,
        "pcb_envelope": box(px, (PCB_FRONT_Y - PCB_PARTS_H, PCB_FRONT_Y), pz),
        "radar_pins": box(RADAR_PINS_X, RADAR_PINS_Y, RADAR_PINS_Z),
    }
    for name, sx in CAMS.items():
        h = CAM_BOARD / 2
        board = cq.Solid.makeBox(CAM_BOARD, CAM_BOARD, CAM_BOARD_T, cq.Vector(-h, -h, 0))
        for hx, hy in CAM_HOLES:
            board = board.cut(local_cyl(hx, hy, -1, CAM_BOARD_T + 1, CAM_HOLE_D))
        lens = local_cyl(0, 0, CAM_BOARD_T, CAM_LENS_TOP, CAM_LENS_D)
        conn = box(CAM_CONN_X, CAM_CONN_Y, CAM_CONN_Z)
        m[f"cam{name}_board"] = pose(board, sx)
        m[f"cam{name}_lens"] = pose(lens, sx)
        m[f"cam{name}_conn"] = pose(conn, sx)
    return m


def bar_print_orient(bar: cq.Shape) -> cq.Shape:
    """Back face (y = 0) down on z = 0, bosses up, centred in x and y."""
    s = bar.rotate((0, 0, 0), (1, 0, 0), -90.0)   # (x, y, z) -> (x, z, -y)
    bb = s.BoundingBox()
    return s.translate(cq.Vector(-(bb.xmin + bb.xmax) / 2, -(bb.ymin + bb.ymax) / 2, -bb.zmin))


# --------------------------------------------------------------------------
# Checks
# --------------------------------------------------------------------------
class Checker:
    def __init__(self):
        self.fails = 0

    def ok(self, cond: bool, msg: str):
        print(("PASS  " if cond else "FAIL  ") + msg)
        if not cond:
            self.fails += 1


def inter_vol(a: cq.Shape, b: cq.Shape) -> float:
    try:
        return abs(a.intersect(b).Volume())
    except Exception:  # noqa: BLE001
        return float("nan")


def check(tower, bar, coupon, mock, bar_printed, letters_ok) -> int:
    c = Checker()
    print("\n=== 1. Solids ===")
    for name, s in [("tower", tower), ("camera bar", bar), ("camera bar (print)", bar_printed), ("coupon", coupon)]:
        n = len(s.Solids())
        bb = s.BoundingBox()
        c.ok(s.isValid() and n == 1, f"{name}: valid={s.isValid()} solids={n}  "
             f"bbox x[{bb.xmin:.2f},{bb.xmax:.2f}] y[{bb.ymin:.2f},{bb.ymax:.2f}] z[{bb.zmin:.2f},{bb.zmax:.2f}]  "
             f"volume={s.Volume():.1f} mm^3")

    print("\n=== 2. Interference (must be < 0.01 mm^3) ===")
    pairs = [("tower", tower, "bar", bar)]
    for k in ("pcb_board", "pcb_envelope", "radar_pins"):
        pairs.append(("tower", tower, k, mock[k]))
    for k in ("pcb_board", "pcb_envelope"):
        pairs.append(("bar", bar, k, mock[k]))
    for n in CAMS:
        for part in ("board", "lens", "conn"):
            pairs.append(("bar", bar, f"cam{n}_{part}", mock[f"cam{n}_{part}"]))
    for n in CAMS:
        for part in ("board", "lens", "conn"):
            pairs.append(("tower", tower, f"cam{n}_{part}", mock[f"cam{n}_{part}"]))
    for an, a, bn, b in pairs:
        v = inter_vol(a, b)
        c.ok(v < 0.01, f"{an} x {bn}: {v:.4f} mm^3")

    print("\n=== 3. Boss positions ===")
    for i, (x, z) in enumerate(PCB_HOLES_XZ, 1):
        probe = cyl_y(x, z, PCB_FRONT_Y - 1, PCB_BACK_Y + M3_INSERT_DEPTH - 0.05, 2.0)
        v = inter_vol(probe, tower)
        behind = tower.isInside(cq.Vector(x + 2.5, PCB_BACK_Y + 0.1, z), 1e-4)
        front = tower.isInside(cq.Vector(x + 2.5, PCB_BACK_Y - 0.1, z), 1e-4)
        c.ok(v < 0.01 and behind and not front,
             f"PCB H{i} at (x={x:.2f}, z={z:.2f}): probe hit {v:.4f} mm^3, "
             f"boss at y={PCB_BACK_Y + 0.1:.1f}: {behind}, at y={PCB_BACK_Y - 0.1:.1f}: {front}")
    for n, sx in CAMS.items():
        for hx, hy in CAM_HOLES:
            probe = pose(local_cyl(hx, hy, CAM_BOARD_T + 1, -M2_INSERT_DEPTH + 0.05, 2.0), sx)
            v = inter_vol(probe, bar)
            p_in = to_world(sx, (hx + 2.5, hy, -0.1))
            p_out = to_world(sx, (hx + 2.5, hy, +0.1))
            ins = bar.isInside(cq.Vector(*p_in), 1e-4)
            out = bar.isInside(cq.Vector(*p_out), 1e-4)
            hc = to_world(sx, (hx, hy, 0))
            c.ok(v < 0.01 and ins and not out,
                 f"cam {n} hole ({hx:+.0f},{hy:+.0f}) at ({hc[0]:.2f},{hc[1]:.2f},{hc[2]:.2f}): "
                 f"probe hit {v:.4f} mm^3, boss 0.1 behind board: {ins}, 0.1 in front: {out}")
    # pose() and rot_matrix() must agree
    v = cq.Vertex.makeVertex(3.0, 5.0, 7.0)
    for n, sx in CAMS.items():
        pv = pose(v, sx).Center()
        d = np.linalg.norm(np.array([pv.x, pv.y, pv.z]) - to_world(sx, (3, 5, 7)))
        c.ok(d < 1e-6, f"cam {n}: CAD pose matches matrix R (error {d:.2e} mm)")

    print("\n=== 4. Camera boss length (tip to plate front, along axis) ===")
    lens = []
    for sx in CAMS.values():
        back_dir = -rot_matrix(sx)[:, 2]
        for hx, hy in CAM_HOLES:
            p = to_world(sx, (hx, hy, 0))
            lens.append((-BAR_PLATE_T - p[1]) / back_dir[1])
    print(f"      min {min(lens):.2f} mm, max {max(lens):.2f} mm")
    # the M2 hole may run on into the plate; it must stay blind (not open on the back face)
    worst = max(to_world(sx, (hx, hy, -M2_INSERT_DEPTH))[1] + M2_INSERT_HOLE_D / 2
                for sx in CAMS.values() for hx, hy in CAM_HOLES)
    c.ok(worst < -1.0, f"M2 holes stay blind: deepest hole edge at y = {worst:.2f} (back face y = 0)")

    print("\n=== 5. Camera geometry ===")
    sa, sb = CAMS["A"], CAMS["B"]
    oa, ob = optical_centre(sa), optical_centre(sb)
    da, db = rot_matrix(sa)[:, 2], rot_matrix(sb)[:, 2]
    for n, sx in CAMS.items():
        oc, pb = optical_centre(sx), cam_origin(sx)
        print(f"      cam {n}: optical centre ({oc[0]:.3f}, {oc[1]:.3f}, {oc[2]:.3f}), "
              f"origin Pb ({pb[0]:.3f}, {pb[1]:.3f}, {pb[2]:.3f})")
    c.ok(all(abs(cam_origin(sx)[1] - CAM_ORIGIN_Y) < 1e-9 for sx in CAMS.values()),
         f"camera origins at y = {CAM_ORIGIN_Y:.3f}")
    dist = np.linalg.norm(ob - oa)
    c.ok(abs(dist - BASELINE) < 1e-6, f"optical centre distance {dist:.3f} mm (E1)")
    w0 = oa - ob
    a, b, cc, d, e = da @ da, da @ db, db @ db, da @ w0, db @ w0
    den = a * cc - b * b
    s = (b * e - cc * d) / den
    t = (a * e - b * d) / den
    pa, pb = oa + s * da, ob + t * db
    gap = np.linalg.norm(pa - pb)
    mid = (pa + pb) / 2
    centre = (oa + ob) / 2
    ahead = centre[1] - mid[1]   # forward is -y
    c.ok(gap < 1e-6 and s > 0 and t > 0 and abs(ahead - CONVERGE_DIST) < 1e-6
         and abs(mid[0]) < 1e-6 and abs(mid[2] - LENS_HEIGHT) < 1e-6,
         f"optical axes: closest gap {gap:.2e} mm, crossing at ({mid[0]:.3f}, {mid[1]:.3f}, {mid[2]:.3f}), "
         f"{ahead:.3f} mm in front of the centre of the baseline (E3)")
    print(f"      TOE = {TOE:.3f} deg, axis A = ({da[0]:.4f}, {da[1]:.4f}, {da[2]:.4f}), "
          f"axis B = ({db[0]:.4f}, {db[1]:.4f}, {db[2]:.4f})")
    c.ok(abs(da[2]) < 1e-12 and abs(db[2]) < 1e-12 and da[1] < 0 and db[1] < 0
         and np.sign(da[0]) == -sa and np.sign(db[0]) == -sb,
         "axes level (z = 0), point forward and toward x = 0 (E3)")
    img_xa = rot_matrix(sa) @ np.array(IMAGE_X_LOCAL)
    e2 = (ob - oa) @ img_xa / BASELINE
    c.ok(e2 >= 0.9, f"E2: B on the +X side of A's image: dot(OC_B - OC_A, X_A) / {BASELINE:.0f} = {e2:.4f} "
         f"(cos TOE = {math.cos(math.radians(TOE)):.4f}); image X of A = "
         f"({img_xa[0]:.4f}, {img_xa[1]:.4f}, {img_xa[2]:.4f})")
    loc_xa = rot_matrix(sa)[:, 0]
    print(f"      (local X of A = R(A).(1,0,0) = ({loc_xa[0]:.4f}, {loc_xa[1]:.4f}, {loc_xa[2]:.4f}) "
          f"points to the left looking out; dot with it = {(ob - oa) @ loc_xa / BASELINE:.4f})")

    print("\n=== 6. Bar screws ===")
    for x, z in BAR_SCREWS_XZ:
        probe = cyl_y(x, z, 10.0, -6.4, 3.0)
        vt, vb = inter_vol(probe, tower), inter_vol(probe, bar)
        c.ok(vt < 0.01 and vb < 0.01, f"screw at (x={x:+.0f}, z={z:.0f}): probe hits tower {vt:.4f}, bar {vb:.4f} mm^3")

    print("\n=== 7. Print bounding boxes ===")
    bb = bar_printed.BoundingBox()
    bar_l, bar_w = bb.xlen, bb.ylen
    c.ok(abs(bb.xlen - (BAR_X[1] - BAR_X[0])) < 0.05 and abs(bb.ylen - (BAR_Z[1] - BAR_Z[0])) < 0.05
         and bb.zlen <= 25 and abs(bb.zmin) < 0.01,
         f"camera bar print box {bb.xlen:.2f} x {bb.ylen:.2f} x {bb.zlen:.2f}")
    # bar on the diagonal of the bed, BED_MARGIN at each edge (study 13.1, E10)
    side = BED - 2 * BED_MARGIN
    diag = (bar_l + bar_w) / math.sqrt(2)
    l_max = math.sqrt(2) * side - bar_w
    c.ok(diag <= side, f"P1S bed: (L + W) / sqrt(2) = {diag:.2f} <= {side:.0f} mm; "
         f"L_max = {l_max:.2f} mm, spare length {l_max - bar_l:.2f} mm")
    bb = tower.BoundingBox()
    c.ok(abs(bb.xlen - 110) < 0.05 and abs(bb.ylen - 110) < 0.05 and abs(bb.zlen - 151) < 0.05 and abs(bb.zmin) < 0.01,
         f"tower box {bb.xlen:.2f} x {bb.ylen:.2f} x {bb.zlen:.2f}")
    c.ok(abs(tower.Volume() - TOWER_VOLUME) < 0.5,
         f"tower volume {tower.Volume():.1f} mm^3 (must be {TOWER_VOLUME:.1f} +/- 0.5)")
    bb = coupon.BoundingBox()
    print(f"      coupon box {bb.xlen:.2f} x {bb.ylen:.2f} x {bb.zlen:.2f}")
    print(f"      letters engraved: {letters_ok}")

    print("\n=== 8. Bar ends ===")
    wall_in = BAR_X[1] - BAR_RIM_T
    h = CAM_BOARD / 2
    corner_x = max(abs(to_world(sx, (cx, cy, cz))[0]) for sx in CAMS.values()
                   for cx in (-h, h) for cy in (-h, h) for cz in (0.0, CAM_BOARD_T))
    back = box((-BIG, BIG), (-BIG, 0), (-BIG, BIG))
    boss_x = 0.0
    for sx in CAMS.values():
        for hx, hy in CAM_HOLES:
            bbx = pose(local_cyl(hx, hy, 0, -CAM_BOSS_LEN, CAM_BOSS_D), sx).intersect(back).BoundingBox()
            boss_x = max(boss_x, abs(bbx.xmin), abs(bbx.xmax))
    print(f"      outermost |x|: camera board corner {corner_x:.2f}, boss {boss_x:.2f} "
          f"(end wall inner face {wall_in:.2f}, outer face {BAR_X[1]:.2f})")
    c.ok(wall_in - corner_x > BOARD_WALL_MIN,
         f"board corner to end wall inner face: {wall_in - corner_x:.2f} mm (> {BOARD_WALL_MIN:.1f})")
    c.ok(boss_x < BAR_X[1], f"bosses stay inside the bar ends: {boss_x:.2f} < {BAR_X[1]:.2f}")

    print(f"\n{'ALL CHECKS PASSED' if c.fails == 0 else f'{c.fails} CHECK(S) FAILED'}")
    return c.fails


# --------------------------------------------------------------------------
# Output
# --------------------------------------------------------------------------
def export_all(tower, bar, bar_printed, coupon, mock):
    def stl(s, name):
        cq.exporters.export(cq.Workplane().add(s), str(OUT_DIR / name), tolerance=STL_TOL, angularTolerance=STL_ANG_TOL)

    def step(s, name):
        cq.exporters.export(cq.Workplane().add(s), str(OUT_DIR / name))

    stl(tower, "enclosure-v1-tower.stl")
    step(tower, "enclosure-v1-tower.step")
    stl(bar_printed, "enclosure-v1-camera-bar-r2.stl")
    step(bar_printed, "enclosure-v1-camera-bar-r2.step")
    stl(coupon, "insert-test-coupon.stl")

    asm = cq.Assembly(name="enclosure-v1")
    asm.add(tower, name="tower", color=cq.Color(0.95, 0.55, 0.15))
    asm.add(bar, name="camera_bar", color=cq.Color(0.95, 0.55, 0.15))
    asm.add(mock["pcb_board"], name="pcb_board", color=cq.Color(0.1, 0.55, 0.2))
    asm.add(mock["pcb_envelope"], name="pcb_envelope", color=cq.Color(0.6, 0.8, 0.6, 0.3))
    asm.add(mock["radar_pins"], name="radar_pins", color=cq.Color(0.8, 0.7, 0.2))
    for n in CAMS:
        for part in ("board", "lens", "conn"):
            asm.add(mock[f"cam{n}_{part}"], name=f"cam{n}_{part}", color=cq.Color(0.15, 0.15, 0.18))
    asm.save(str(OUT_DIR / "enclosure-v1-assembly.step"))


def render(tower, bar, mock):
    import vtk

    def poly(shape, tol=0.1):
        verts, tris = shape.tessellate(tol, 0.2)
        pts = vtk.vtkPoints()
        for v in verts:
            pts.InsertNextPoint(v.x, v.y, v.z)
        cells = vtk.vtkCellArray()
        for t in tris:
            cells.InsertNextCell(3)
            for i in t:
                cells.InsertCellPoint(i)
        pd = vtk.vtkPolyData()
        pd.SetPoints(pts)
        pd.SetPolys(cells)
        nf = vtk.vtkPolyDataNormals()
        nf.SetInputData(pd)
        nf.SetFeatureAngle(30)
        nf.SplittingOn()
        nf.Update()
        return nf.GetOutput()

    print_col = (0.93, 0.55, 0.18)
    items = [(tower, print_col, 1.0), (bar, print_col, 1.0),
             (mock["pcb_board"], (0.1, 0.5, 0.2), 1.0), (mock["pcb_envelope"], (0.4, 0.75, 0.45), 0.25),
             (mock["radar_pins"], (0.85, 0.75, 0.2), 1.0)]
    for n in CAMS:
        items.append((mock[f"cam{n}_board"], (0.12, 0.12, 0.15), 1.0))
        items.append((mock[f"cam{n}_lens"], (0.25, 0.25, 0.3), 1.0))
        items.append((mock[f"cam{n}_conn"], (0.85, 0.85, 0.85), 1.0))
    actors = []
    for shape, col, op in items:
        m = vtk.vtkPolyDataMapper()
        m.SetInputData(poly(shape))
        a = vtk.vtkActor()
        a.SetMapper(m)
        a.GetProperty().SetColor(*col)
        a.GetProperty().SetOpacity(op)
        a.GetProperty().SetSpecular(0.15)
        actors.append(a)
        # edge outlines
        fe = vtk.vtkFeatureEdges()
        fe.SetInputData(poly(shape))
        fe.BoundaryEdgesOn()
        fe.FeatureEdgesOn()
        fe.SetFeatureAngle(40)
        fe.ManifoldEdgesOff()
        fe.NonManifoldEdgesOff()
        em = vtk.vtkPolyDataMapper()
        em.SetInputConnection(fe.GetOutputPort())
        em.ScalarVisibilityOff()
        ea = vtk.vtkActor()
        ea.SetMapper(em)
        ea.GetProperty().SetColor(0.2, 0.2, 0.2)
        ea.GetProperty().SetOpacity(0.6 if op == 1.0 else 0.2)
        actors.append(ea)

    views = {
        "enclosure-v1-front-iso.png": ((1.0, -1.3, 0.8), (0, 0, 1), False),
        "enclosure-v1-rear-iso.png": ((-1.0, 1.3, 0.8), (0, 0, 1), False),
        "enclosure-v1-front.png": ((0, -1, 0), (0, 0, 1), True),
        "enclosure-v1-top.png": ((0, 0, 1), (0, 1, 0), True),
    }
    centre = (0, 10, 75)
    for name, (d, up, para) in views.items():
        r = vtk.vtkRenderer()
        r.SetBackground(0.97, 0.97, 0.97)
        for a in actors:
            r.AddActor(a)
        w = vtk.vtkRenderWindow()
        w.SetOffScreenRendering(1)
        w.SetMultiSamples(8)
        w.AddRenderer(r)
        w.SetSize(RENDER_W, RENDER_H)
        cam = r.GetActiveCamera()
        cam.SetFocalPoint(*centre)
        dn = np.array(d) / np.linalg.norm(d)
        cam.SetPosition(*(np.array(centre) + 1000 * dn))
        cam.SetViewUp(*up)
        if para:
            cam.ParallelProjectionOn()
        r.ResetCamera()
        cam.Zoom(1.15)
        r.ResetCameraClippingRange()
        w.Render()
        f = vtk.vtkWindowToImageFilter()
        f.SetInput(w)
        f.Update()
        wr = vtk.vtkPNGWriter()
        wr.SetFileName(str(OUT_DIR / name))
        wr.SetInputConnection(f.GetOutputPort())
        wr.Write()
        print(f"wrote {name}")


def main() -> int:
    print(f"TOE = {TOE:.3f} deg, PCB holes (x, z): " + ", ".join(f"({x:.2f}, {z:.2f})" for x, z in PCB_HOLES_XZ))
    tower = make_tower()
    bar, letters_ok = make_bar()
    coupon = make_coupon()
    mock = make_mockups()
    bar_printed = bar_print_orient(bar)
    export_all(tower, bar, bar_printed, coupon, mock)
    if "--render" in sys.argv:
        render(tower, bar, mock)
    fails = check(tower, bar, coupon, mock, bar_printed, letters_ok)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
