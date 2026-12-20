#!/usr/bin/env python3
"""Make the print files for the FlopShot enclosure v1 (open frame).

Three printed parts:
  1. Camera bar, revision 3: a flanged plate that holds the two Innomaker
     U20CAM-9281M cameras and the timing/strobe board. Camera B is on the
     left as seen from the front, camera A on the right (so B is to the
     right of A when looking out of the lens, toward the target). The
     optical centres are 250 mm apart. The cameras are level and toed in so
     the optical axes cross on the centre plane, 600 mm in front of the
     centre of the baseline. The camera mounts are the same as revision 2.
     The board (revision N) is turned 180 degrees in its plane (upside
     down) and screws to four posts on a central plate of the bar. The
     centre of the two emitter rows is at the height of the optical centres.
  2. Tower, revision 2: base plate, upright wall, two gussets. It only holds
     the bar (four M3 screws from the rear). It has no board supports. It
     has loops for cable ties on the rear of the wall and slots for cable
     ties in the base.
  3. Insert test coupon: one M3 and one M2 boss to test heat-set inserts.

This script makes only camera bar revision 3 and tower revision 2. The files
of camera bar revision 2 and tower revision 1 come from an earlier commit
(see README.md).

All positions of the board come from the KiCad file of the board
(../timing-strobe-board/archive/rev-N/timing-strobe-board.kicad_pcb, the board of revision N).

Run:  python3 make_enclosure.py            (build, export, check)
      python3 make_enclosure.py --render   (also write PNG renders)
Needs: cadquery, trimesh, shapely. VTK (comes with cadquery) for --render.

All dimensions are in millimetres. Coordinates are the assembled position:
x = right as seen from the front, y = to the rear, z = up, ground is z = 0.
The front of the unit faces -y (toward the ball).
"""

from __future__ import annotations

import math
import re
import sys
from pathlib import Path

import numpy as np
import cadquery as cq

# --------------------------------------------------------------------------
# PARAMETERS
# --------------------------------------------------------------------------
OUT_DIR = Path(__file__).resolve().parent
KICAD_PCB = OUT_DIR.parent / "timing-strobe-board" / "archive" / "rev-N" / "timing-strobe-board.kicad_pcb"   # the enclosure is for rev N
R2_BAR_STEP = OUT_DIR / "enclosure-v1-camera-bar-r2.step"   # for the check that the camera mounts did not change

# Heat-set insert holes
M3_INSERT_HOLE_D = 4.0    # hole for M3 heat-set insert
M2_INSERT_HOLE_D = 3.2    # hole for M2 heat-set insert
M3_INSERT_DEPTH = 10.0    # M3 hole depth in the board posts (from tip)
M3_LEAD_IN = 0.4          # chamfer at the mouth of the M3 hole
M2_INSERT_DEPTH = 5.5     # M2 hole depth in camera bosses (from tip)
BAR_INSERT_DEPTH = 6.5    # M3 hole depth in camera bar pads (from back face)

# Tower base plate (not changed)
BASE_X = (-55.0, 55.0)
BASE_Y = (-35.0, 75.0)
BASE_T = 4.0              # thickness
BASE_CORNER_R = 4.0       # radius of the four vertical corner edges
BASE_HOLE_D = 4.5         # floor screw holes
BASE_HOLES = [(-47.0, -28.0), (47.0, -28.0), (-40.0, 66.0), (40.0, 66.0)]
TIE_SLOT_X = 8.0          # cable-tie slot: long side (ties to about 5 mm wide)
TIE_SLOT_Y = 3.0          # cable-tie slot: short side
TIE_SLOTS = [(-20.0, 58.0), (20.0, 58.0), (-20.0, 66.0), (20.0, 66.0)]   # long side along x
# Slots for the cable bundle at the rear of the base: long side along y, so that a
# tie holds a bundle that goes to the rear (to the PC). (x, y) of the slot centres.
BUNDLE_SLOTS = [(-8.0, 46.0), (8.0, 46.0), (-8.0, 66.0), (8.0, 66.0)]

# Tower wall (front face is y = 0)
WALL_T = 4.0
WALL_H = 151.0

# Gussets behind the wall
GUSSET_T = 4.0
# (y, z). Revision 2: the gussets end 4 mm before the rear edge of the base, so that they
# do not overhang the rounded corners of the base (revision 1: y = 75).
GUSSET_PROFILE = [(4.0, 4.0), (71.0, 4.0), (71.0, 10.0), (4.0, 151.0)]

# Loops for cable ties on the rear face of the wall (a tunnel along x between
# the wall and a cover). The cables go down the rear of the wall on the covers.
LOOP_X = 0.0              # x of the column of loops
LOOP_Z = [135.0, 100.0, 65.0, 30.0]   # z of the tunnel centres
LOOP_W = 10.0             # length of the tunnel (x)
LOOP_COVER = 2.5          # thickness of the cover (y)
LOOP_END = 2.5            # material above and below the tunnel (z)

# Timing/strobe board (not printed). Revision N, 99 mm x 99 mm. The board is
# turned 180 degrees in its plane: a KiCad point (xk, yk) is (X1 - xk) from the
# left edge and (Y1 - yk) from the top edge, seen from the front.
PCB_T = 1.6
PCB_HOLE_D = 3.2          # PCB mounting hole (mock-up only)
PCB_PARTS_H = 18.0        # height of the component envelope in front of the PCB
EMITTER_REFS = [f"D{i}" for i in range(10, 22)]   # the two emitter rows
HOLE_REFS = ["H1", "H2", "H3", "H4"]
NO_LEAD_PREFIX = ("H", "TH")   # mounting and tooling holes: no lead behind the board
LEAD_H = 3.0              # length of a through-hole lead behind the board (sockets, headers, pegs)
RADAR_REF = "A1"
RADAR_LEAD_H = 4.6        # length of the radar module pins behind the board (as revision 2)
LEAD_PAD_MIN = 2.0        # smallest side of the box that models one lead and its solder
# Support pads (no screw) behind the board. Revision 2 had the first two on the
# tower at these KiCad positions; they keep their position on the board. The third
# pad is behind the middle of the controller sockets (J2, J3), at world (-20, 62).
PADS_KICAD = [(193.55, 112.0), (114.55, 114.0), (170.05, 115.0)]
PAD_D = 8.0
PAD_LEAD_MIN = 1.0        # least distance from a support pad to a through-hole pad or lead (in the board plane)

# USB plugs at the left edge (after the turn)
USB_PLUG_W = 12.5         # USB-C plug body: width
USB_PLUG_T = 6.5          # thickness
USB_PLUG_L = 25.0         # length
USB_CABLE_L = 30.0        # first part of the cable that must be free
USB_CABLE_D = 6.5         # box for the cable (square)
J1_REF = "J1"
J1_OVERHANG = 0.45        # J1 stands this much past the board edge (board README)
J1_AXIS_H = 1.65          # centre of J1 above the front of the board (J1 is 3.3 mm tall)
CTRL_ROWS = ("J2", "J3")  # the two socket strips of the ESP32-S3 controller board
CTRL_W = 28.0             # width of the controller board
CTRL_PIN_TO_END = 1.6     # last pin to the USB end of the controller board (board README, item 15)
CTRL_USB_PAST_END = 1.2   # USB sockets past the end of the controller board (board README, item 15)
CTRL_USB_AXIS_H = 14.2    # centre of the USB sockets above the front of the board
                          # (controller underside 11 mm + its board 1.6 mm + half a USB-C socket)
CTRL_USB_SOCKET_W = 9.0   # width of one USB-C socket
# JST PH plugs of the camera cables in J4 and J5 (housing and the first part of the wires)
JST_REFS = {"J4": "A", "J5": "B"}
JST_BOX_L = 26.0
JST_BOX_W = 10.0
JST_BOX_T = 5.0

# Camera bar: the arms of revision 2
BAR_X = (-150.0, 150.0)
BAR_Z = (109.0, 151.0)
BAR_PLATE_T = 5.0         # plate y in [-BAR_PLATE_T, 0]
BAR_RIM_DEPTH = 14.0      # rim flanges y in [-BAR_RIM_DEPTH, 0]
BAR_RIM_T = 3.0           # rim flange thickness
BAR_PAD_D = 9.0           # insert pad diameter
BAR_PAD_LEN = 8.0         # insert pad length (y from 0 to -BAR_PAD_LEN)
# Camera bar revision 3: central plate for the board, and a wing at the left for
# the cable ties of the USB cables.
CENTRE_X = (-55.0, 55.0)  # same width as the tower wall
CENTRE_Z0 = 30.0          # bottom edge of the central plate and the wing
WING_X0 = -80.0           # left edge of the wing
WING_CHAMFER = 10.0       # 45 degree chamfer at the bottom-left corner of the wing (the bar then fits the bed)
NOTCH_X = (-80.0, -55.0)  # the bottom rim is lower here, for the plug of J1
NOTCH_DEPTH = 11.0
PCB_STANDOFF = 8.0        # front face of the plate to the rear face of the board
POST_D_BASE = 11.0        # board post (cone frustum): diameter at the plate
POST_D_TIP = 7.0          # diameter at the tip
RELIEF_DEPTH = 2.0        # pocket in the plate behind the radar pins
RELIEF_MARGIN = 3.0
# Bar screws (tower to bar): clearance holes in the wall, insert pads on the bar.
# (+-42, 120) are the same as revision 2. (+-30, 38) are below the board.
BAR_SCREW_CLEAR_D = 3.4
BAR_SCREWS_XZ = [(-42.0, 120.0), (42.0, 120.0), (-30.0, 38.0), (30.0, 38.0)]
SCREWDRIVER_D = 7.0       # free space behind each screw (shaft and head)
# Pairs of cable-tie slots through the bar plate: (x, z of the cable, name).
# The two slots of a pair are TIE_PAIR_PITCH apart in z, long side along x. The pairs for
# J4 and J5 are near the end of the space of the camera-cable plug and its wires (JST_BOX_L).
TIE_PAIR_PITCH = 8.0
BAR_TIE_PAIRS = [(98.0, 120.0, "camera A"), (72.0, 120.0, "J4"),
                 (-98.0, 120.0, "camera B"), (-72.0, 120.0, "J5"),
                 (-67.5, 100.0, "J1 (USB-C power)"), (-67.5, 62.0, "controller USB"),
                 (62.0, 135.0, "arm right"), (-62.0, 135.0, "arm left")]
# The "arm" pairs are on each bar arm next to the central plate, outside the tower wall
# (x +-55): a cable on the rear of the bar has a tie point before it crosses the gusset.
TIE_REAR_FREE = 20.0      # space behind each slot (y) that must be free of the tower
TIE_MIN_WALL = 2.0        # least distance from a slot to a post, pad, screw boss or camera support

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

# Camera arrangement (camera geometry study, section 13). Not changed from revision 2.
BASELINE = 250.0          # distance between the two OPTICAL CENTRES (E1)
OPTICAL_CENTRE_DEPTH = 10.0  # optical centre is this far in front of the board back face,
                          # on the optical axis: local point (0, 0, 10) (first value, study 13.1)
OPTICAL_CENTRE_DEPTH_ALT = 22.3  # calculated from the measured baseline (study 13.1), for information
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

# View of each camera
FOCAL_PX = 1372.0
IMAGE_W_PX = 1280
IMAGE_H_PX = 800
VIEW_RANGE = 2000.0       # length of the view cone that is checked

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
COUPON_BOSS_D_BASE = 11.0
COUPON_BOSS_D_TIP = 7.0

# Check values
TOWER_VOLUME = 155365.2   # tower revision 2 must not change without a reason (mm^3)
BED = 256.0               # Bambu Lab P1S bed side (E10)
BED_MARGIN = 5.0          # margin at each edge of the bed (study 13.1)
BED_EXCLUDE = (18.0, 28.0)  # area at the front-left corner where the P1S cannot print
                          # (x, y; Bambu Studio). The margin is also kept from it.
OVERHANG_LIMIT = 50.0     # degrees from the vertical
BRIDGE_MAX = 10.0         # a downward face steeper than the limit is a bridge; it must be shorter
BOARD_WALL_MIN = 1.0      # least clearance from a camera board corner to an end wall
MIN_GAP = 0.5             # least gap between the board (with its parts) and any other part
# Camera image frame (X right, Y down, Z forward, looking out of the lens) in
# camera local coordinates. The local frame of this script has X to the left
# and Y up, so the image frame is the local frame turned 180 deg about Z.
IMAGE_X_LOCAL = (-1.0, 0.0, 0.0)

# Export
STL_TOL = 0.02
STL_ANG_TOL = 0.1
RENDER_W = 1400
RENDER_H = 1000
BAR_NAME = "enclosure-v1-camera-bar-r3"
TOWER_NAME = "enclosure-v1-tower-r2"


# --------------------------------------------------------------------------
# The board, from the KiCad file
# --------------------------------------------------------------------------
def _parse_sexpr(text: str) -> list:
    toks = re.findall(r'\(|\)|"(?:[^"\\]|\\.)*"|[^\s()]+', text)
    stack: list[list] = [[]]
    for t in toks:
        if t == "(":
            stack.append([])
        elif t == ")":
            e = stack.pop()
            stack[-1].append(e)
        else:
            stack[-1].append(t[1:-1] if t.startswith('"') else t)
    return stack[0][0]


def _kids(e: list, name: str) -> list:
    return [q for q in e if isinstance(q, list) and q and q[0] == name]


def read_board(path: Path) -> dict:
    """Footprints (position, rotation, pads in board coordinates) and board edges."""
    root = _parse_sexpr(path.read_text())
    fps = {}
    for fp in _kids(root, "footprint"):
        at = _kids(fp, "at")[0]
        x0, y0 = float(at[1]), float(at[2])
        rot = float(at[3]) if len(at) > 3 else 0.0
        refs = [q[2] for q in _kids(fp, "fp_text") if q[1] == "reference"]
        refs += [q[2] for q in _kids(fp, "property") if q[1] == "Reference"]
        ref = refs[0]
        c, s = math.cos(math.radians(rot)), math.sin(math.radians(rot))
        pads = []
        for p in _kids(fp, "pad"):
            pa = _kids(p, "at")[0]
            px, py = float(pa[1]), float(pa[2])
            sz = _kids(p, "size")[0]
            # KiCad: rotation is counter-clockwise on the screen (y down)
            pads.append(dict(name=p[1], kind=p[2], x=x0 + px * c + py * s, y=y0 - px * s + py * c,
                             w=float(sz[1]), h=float(sz[2])))
        fps[ref] = dict(x=x0, y=y0, rot=rot, pads=pads)
    xs, ys = [], []
    for g in _kids(root, "gr_line"):
        if _kids(g, "layer")[0][1] == "Edge.Cuts":
            for k in ("start", "end"):
                q = _kids(g, k)[0]
                xs.append(float(q[1]))
                ys.append(float(q[2]))
    return dict(fps=fps, x0=min(xs), x1=max(xs), y0=min(ys), y1=max(ys))


BOARD = read_board(KICAD_PCB)
PCB_W = BOARD["x1"] - BOARD["x0"]
PCB_H = BOARD["y1"] - BOARD["y0"]
EMIT_KX = float(np.mean([BOARD["fps"][r]["x"] for r in EMITTER_REFS]))
EMIT_KY = float(np.mean([BOARD["fps"][r]["y"] for r in EMITTER_REFS]))
# Height: the centre of the two emitter rows is at the height of the optical centres.
EMIT_FROM_TOP = BOARD["y1"] - EMIT_KY
PCB_TOP_Z = LENS_HEIGHT + EMIT_FROM_TOP
PCB_BOTTOM_Z = PCB_TOP_Z - PCB_H
PCB_BACK_Y = -BAR_PLATE_T - PCB_STANDOFF
PCB_FRONT_Y = PCB_BACK_Y - PCB_T
PCB_X = (-PCB_W / 2, PCB_W / 2)   # the board is centred on the bar


def k2w(xk: float, yk: float) -> tuple[float, float]:
    """KiCad board point -> world (x, z), board turned 180 degrees, seen from the front."""
    x = PCB_X[0] + (BOARD["x1"] - xk)
    z = PCB_TOP_Z - (BOARD["y1"] - yk)
    return x, z


def fp_xz(ref: str) -> tuple[float, float]:
    f = BOARD["fps"][ref]
    return k2w(f["x"], f["y"])


PCB_HOLES_XZ = [fp_xz(r) for r in HOLE_REFS]
PADS_XZ = [k2w(*p) for p in PADS_KICAD]
EMIT_XZ = k2w(EMIT_KX, EMIT_KY)


def _lead_pads() -> list[tuple[str, dict]]:
    out = []
    for ref, f in BOARD["fps"].items():
        if re.match(r"^(H|TH)\d+$", ref):
            continue
        for p in f["pads"]:
            if p["kind"] in ("thru_hole", "np_thru_hole"):
                out.append((ref, p))
    return out


LEAD_PADS = _lead_pads()


# --------------------------------------------------------------------------
# Derived values
# --------------------------------------------------------------------------
# toe of each camera toward the other (E3): 11.768 deg for 250 / 600
TOE = math.degrees(math.atan((BASELINE / 2) / CONVERGE_DIST))
CAM_HOLES = [(sx * CAM_HOLE_PITCH / 2, sy * CAM_HOLE_PITCH / 2) for sx in (-1, 1) for sy in (-1, 1)]
# E2: camera B must be on the +X side of camera A's image frame (to the right
# when looking out of the lens, toward the target). Looking out of the unit,
# right is -x. So B is at sx = -1 (left as seen from the front), A at sx = +1.
CAMS = {"A": +1, "B": -1}
BIG = 1000.0
HALF_H = math.degrees(math.atan((IMAGE_W_PX / 2) / FOCAL_PX))
HALF_V = math.degrees(math.atan((IMAGE_H_PX / 2) / FOCAL_PX))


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


def compound(shapes) -> cq.Shape:
    return cq.Compound.makeCompound(list(shapes))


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


def tie_slot_boxes() -> list[tuple[str, cq.Solid]]:
    """Cut tools of the cable-tie slots in the bar plate (through the plate)."""
    out = []
    for x, z, name in BAR_TIE_PAIRS:
        for dz in (-TIE_PAIR_PITCH / 2, TIE_PAIR_PITCH / 2):
            out.append((name, box((x - TIE_SLOT_X / 2, x + TIE_SLOT_X / 2), (-BAR_PLATE_T - 1, 1),
                                  (z + dz - TIE_SLOT_Y / 2, z + dz + TIE_SLOT_Y / 2))))
    return out


def radar_relief_box() -> cq.Solid:
    xs, zs = [], []
    for ref, p in LEAD_PADS:
        if ref == RADAR_REF:
            x, z = k2w(p["x"], p["y"])
            xs.append(x)
            zs.append(z)
    m = RELIEF_MARGIN + LEAD_PAD_MIN / 2
    return box((min(xs) - m, max(xs) + m), (-BAR_PLATE_T - 1, -BAR_PLATE_T + RELIEF_DEPTH), (min(zs) - m, max(zs) + m))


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

    # loops for cable ties on the rear face of the wall: the lower face has a
    # 45 degree chamfer, so the loop prints without supports
    y0, y1 = WALL_T, WALL_T + TIE_SLOT_Y + LOOP_COVER
    for z in LOOP_Z:
        zb, zt = z - TIE_SLOT_X / 2 - LOOP_END, z + TIE_SLOT_X / 2 + LOOP_END
        parts.append(yz_prism(LOOP_X - LOOP_W / 2, LOOP_X + LOOP_W / 2,
                              [(y0 - 0.01, zb - (y1 - y0)), (y1, zb), (y1, zt), (y0 - 0.01, zt)]))
    tower = fuse(*parts)

    cuts = []
    for x, y in BASE_HOLES:
        cuts.append(cq.Solid.makeCylinder(BASE_HOLE_D / 2, BASE_T + 2, cq.Vector(x, y, -1)))
    for x, y in TIE_SLOTS:
        cuts.append(box((x - TIE_SLOT_X / 2, x + TIE_SLOT_X / 2), (y - TIE_SLOT_Y / 2, y + TIE_SLOT_Y / 2), (-1, BASE_T + 1)))
    for x, y in BUNDLE_SLOTS:
        cuts.append(box((x - TIE_SLOT_Y / 2, x + TIE_SLOT_Y / 2), (y - TIE_SLOT_X / 2, y + TIE_SLOT_X / 2), (-1, BASE_T + 1)))
    for x, z in BAR_SCREWS_XZ:
        cuts.append(cyl_y(x, z, -1, WALL_T + 1, BAR_SCREW_CLEAR_D))
    for z in LOOP_Z:
        cuts.append(box((LOOP_X - LOOP_W / 2 - 1, LOOP_X + LOOP_W / 2 + 1), (WALL_T, WALL_T + TIE_SLOT_Y),
                        (z - TIE_SLOT_X / 2, z + TIE_SLOT_X / 2)))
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


def board_posts() -> list[cq.Shape]:
    return [cq.Solid.makeCone(POST_D_BASE / 2, POST_D_TIP / 2, PCB_STANDOFF,
                              cq.Vector(x, -BAR_PLATE_T, z), cq.Vector(0, -1, 0)) for x, z in PCB_HOLES_XZ]


def board_pads() -> list[cq.Shape]:
    return [cyl_y(x, z, -BAR_PLATE_T, PCB_BACK_Y, PAD_D) for x, z in PADS_XZ]


def bar_screw_pads() -> list[cq.Shape]:
    return [cyl_y(x, z, 0, -BAR_PAD_LEN, BAR_PAD_D) for x, z in BAR_SCREWS_XZ]


def camera_bosses() -> list[cq.Shape]:
    back = box((-BIG, BIG), (-BIG, 0), (-BIG, BIG))
    return [pose(local_cyl(hx, hy, 0, -CAM_BOSS_LEN, CAM_BOSS_D), sx).intersect(back)
            for sx in CAMS.values() for hx, hy in CAM_HOLES]


def make_bar(supports: bool = True) -> tuple[cq.Shape, bool]:
    """Camera bar revision 3. supports=False omits the board posts and pads (for gap checks)."""
    t = BAR_PLATE_T
    rim_y = (-BAR_RIM_DEPTH, 0)
    plate = box(BAR_X, (-t, 0), BAR_Z)
    centre = box(CENTRE_X, (-t, 0), (CENTRE_Z0, BAR_Z[1]))
    wing = box((WING_X0, CENTRE_X[0]), (-t, 0), (CENTRE_Z0, BAR_Z[0] + 1.0))
    ch = WING_CHAMFER + 1.0
    wing = wing.cut(cq.Workplane("XZ", origin=(0, 1, 0))
                    .polyline([(WING_X0 - 1, CENTRE_Z0 + ch), (WING_X0 - 1, CENTRE_Z0 - 1), (WING_X0 + ch, CENTRE_Z0 - 1)])
                    .close().extrude(t + 2).val())
    top = box(BAR_X, rim_y, (BAR_Z[1] - BAR_RIM_T, BAR_Z[1]))
    rim_b = (BAR_Z[0], BAR_Z[0] + BAR_RIM_T)
    bot_r = box((CENTRE_X[1], BAR_X[1]), rim_y, rim_b)
    bot_l = box((BAR_X[0], NOTCH_X[0]), rim_y, rim_b)
    bot_n = box(NOTCH_X, (-NOTCH_DEPTH, 0), rim_b)
    endl = box((BAR_X[0], BAR_X[0] + BAR_RIM_T), rim_y, BAR_Z)
    endr = box((BAR_X[1] - BAR_RIM_T, BAR_X[1]), rim_y, BAR_Z)
    parts = [plate, centre, wing, top, bot_r, bot_l, bot_n, endl, endr] + bar_screw_pads()
    if supports:
        parts += board_posts() + board_pads()
    bar = fuse(*parts)

    # camera windows: cut before the bosses; keep them inside the rim (as revision 2)
    inner = box((BAR_X[0] + BAR_RIM_T, BAR_X[1] - BAR_RIM_T), (-BIG, BIG),
                (BAR_Z[0] + BAR_RIM_T, BAR_Z[1] - BAR_RIM_T))
    for sx in CAMS.values():
        a = cq.Solid.makeBox(2 * WIN_NARROW, 2 * WIN_WIDE, 80, cq.Vector(-WIN_NARROW, -WIN_WIDE, -60))
        b = cq.Solid.makeBox(2 * WIN_WIDE, 2 * WIN_NARROW, 80, cq.Vector(-WIN_WIDE, -WIN_NARROW, -60))
        win = pose(a.fuse(b), sx).intersect(inner)
        bar = bar.cut(win)

    # camera bosses, clipped to y <= 0
    for boss in camera_bosses():
        bar = bar.fuse(boss)
    bar = bar.clean()

    # holes
    for x, z in BAR_SCREWS_XZ:
        bar = bar.cut(cyl_y(x, z, 1, -BAR_INSERT_DEPTH, M3_INSERT_HOLE_D))
    for sx in CAMS.values():
        for hx, hy in CAM_HOLES:
            # starts 0.5 in front of the tip so the opening is clean
            bar = bar.cut(pose(local_cyl(hx, hy, 0.5, -M2_INSERT_DEPTH, M2_INSERT_HOLE_D), sx))
    if supports:
        for x, z in PCB_HOLES_XZ:
            bar = bar.cut(m3_insert_hole(x, z, PCB_BACK_Y, +1))
    bar = bar.cut(radar_relief_box())
    for _, s in tie_slot_boxes():
        bar = bar.cut(s)

    letters = make_letters()
    if letters:
        for tl in letters:
            bar = bar.cut(tl)
    return bar.clean(), bool(letters)


def make_coupon() -> cq.Shape:
    plate = box((-COUPON_X / 2, COUPON_X / 2), (-COUPON_Y / 2, COUPON_Y / 2), (0, COUPON_T))
    tip = COUPON_T + COUPON_BOSS_H
    m3 = cq.Solid.makeCone(COUPON_BOSS_D_BASE / 2, COUPON_BOSS_D_TIP / 2, COUPON_BOSS_H,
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
def usb_boxes() -> dict[str, cq.Shape]:
    """Plug and first part of the cable for J1 and for the controller board (left edge)."""
    edge = PCB_X[0]
    # J1
    _, zj = fp_xz(J1_REF)
    yc = PCB_FRONT_Y - J1_AXIS_H
    x_plug = edge - J1_OVERHANG - USB_PLUG_L
    j1 = box((x_plug, edge), (yc - USB_PLUG_T / 2, yc + USB_PLUG_T / 2), (zj - USB_PLUG_W / 2, zj + USB_PLUG_W / 2))
    j1c = box((x_plug - USB_CABLE_L, x_plug), (yc - USB_CABLE_D / 2, yc + USB_CABLE_D / 2),
              (zj - USB_CABLE_D / 2, zj + USB_CABLE_D / 2))
    # controller board: the USB end is at the last socket pin + CTRL_PIN_TO_END
    pads = [p for r in CTRL_ROWS for p in BOARD["fps"][r]["pads"]]
    kx_end = max(p["x"] for p in pads) + CTRL_PIN_TO_END + CTRL_USB_PAST_END
    ky_mid = float(np.mean([BOARD["fps"][r]["y"] for r in CTRL_ROWS]))
    x_face, zc = k2w(kx_end, ky_mid)
    half = CTRL_W / 2 - CTRL_USB_SOCKET_W / 2 + USB_PLUG_W / 2   # any socket position on the end
    yc = PCB_FRONT_Y - CTRL_USB_AXIS_H
    ctrl = box((x_face - USB_PLUG_L - USB_CABLE_L, edge), (yc - USB_PLUG_T / 2, yc + USB_PLUG_T / 2),
               (zc - half, zc + half))
    return {"usb_J1": j1.fuse(j1c).clean(), "usb_controller": ctrl}


def jst_boxes() -> dict[str, cq.Shape]:
    """JST PH plug of each camera cable in J4 / J5 and the first part of its wires."""
    out = {}
    for ref in JST_REFS:
        sig = [p for p in BOARD["fps"][ref]["pads"] if p["name"] != "MP"]
        x, z = k2w(float(np.mean([p["x"] for p in sig])), float(np.mean([p["y"] for p in sig])))
        side = 1.0 if x > 0 else -1.0       # the socket opens to the nearer board edge
        e = PCB_X[1] if side > 0 else PCB_X[0]
        xr = sorted((e, e + side * JST_BOX_L))
        out[f"plug_{ref}"] = box(xr, (PCB_FRONT_Y - JST_BOX_T, PCB_FRONT_Y), (z - JST_BOX_W / 2, z + JST_BOX_W / 2))
    return out


def make_mockups() -> dict[str, cq.Shape]:
    pz = (PCB_BOTTOM_Z, PCB_TOP_Z)
    pcb = box(PCB_X, (PCB_FRONT_Y, PCB_BACK_Y), pz)
    for x, z in PCB_HOLES_XZ:
        pcb = pcb.cut(cyl_y(x, z, PCB_BACK_Y + 1, PCB_FRONT_Y - 1, PCB_HOLE_D))
    leads = []
    for ref, p in LEAD_PADS:
        x, z = k2w(p["x"], p["y"])
        h = max(p["w"], p["h"], LEAD_PAD_MIN) / 2
        ln = RADAR_LEAD_H if ref == RADAR_REF else LEAD_H
        leads.append(box((x - h, x + h), (PCB_BACK_Y, PCB_BACK_Y + ln), (z - h, z + h)))
    m = {
        "pcb_board": pcb,
        "pcb_envelope": box(PCB_X, (PCB_FRONT_Y - PCB_PARTS_H, PCB_FRONT_Y), pz),
        "pcb_leads": compound(leads),
    }
    m.update(usb_boxes())
    m.update(jst_boxes())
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


BOARD_PARTS = ("pcb_board", "pcb_envelope", "pcb_leads", "usb_J1", "usb_controller", "plug_J4", "plug_J5")
CAM_PARTS = [f"cam{n}_{p}" for n in CAMS for p in ("board", "lens", "conn")]


def view_cone(sx: int, depth: float = OPTICAL_CENTRE_DEPTH) -> tuple[np.ndarray, cq.Solid]:
    """Rectangular view pyramid of a camera, from its optical centre to VIEW_RANGE."""
    r = rot_matrix(sx)
    oc = cam_origin(sx) + r @ np.array([0.0, 0.0, depth])
    th, tv = math.tan(math.radians(HALF_H)), math.tan(math.radians(HALF_V))

    def rect(d):
        pts = [oc + r @ np.array([a * d * th, b * d * tv, d]) for a, b in ((1, 1), (-1, 1), (-1, -1), (1, -1))]
        return cq.Wire.makePolygon([cq.Vector(*p) for p in pts], close=True)
    return oc, cq.Solid.makeLoft([rect(0.5), rect(VIEW_RANGE)], True)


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


def to_mesh(shape: cq.Shape, tol: float = 0.2):
    import trimesh
    verts, tris = shape.tessellate(tol, 0.3)
    return trimesh.Trimesh(np.array([[v.x, v.y, v.z] for v in verts]), np.array(tris), process=True)


def surface_points(shape: cq.Shape, n: int = 20000) -> np.ndarray:
    m = to_mesh(shape)
    pts, _ = __import__("trimesh").sample.sample_surface(m, n, seed=1)
    return np.vstack([m.vertices, pts])


def cone_margin(points: np.ndarray, oc: np.ndarray, r: np.ndarray) -> float:
    """Smallest angle (degrees) by which the points are outside the view pyramid (< 0: inside)."""
    loc = (points - oc) @ r
    a, b, c = np.abs(loc[:, 0]), np.abs(loc[:, 1]), loc[:, 2]
    th = np.degrees(np.arctan2(a, c)) - HALF_H
    tv = np.degrees(np.arctan2(b, c)) - HALF_V
    near = np.linalg.norm(loc, axis=1) <= VIEW_RANGE
    m = np.maximum(th, tv)[near]
    return float(m.min()) if m.size else 180.0


def overhangs(mesh) -> list[dict]:
    """Downward faces steeper than OVERHANG_LIMIT (not on the bed), grouped in connected regions."""
    import trimesh
    nz = mesh.face_normals[:, 2]
    zmin = mesh.vertices[mesh.faces][:, :, 2].max(axis=1)
    sel = np.where((nz < -math.sin(math.radians(OVERHANG_LIMIT))) & (zmin > 0.05))[0]
    if sel.size == 0:
        return []
    sset = set(sel.tolist())
    adj = [e for e in mesh.face_adjacency if e[0] in sset and e[1] in sset]
    comps = trimesh.graph.connected_components(adj, nodes=sel, min_len=1)
    out = []
    for c in comps:
        v = mesh.vertices[mesh.faces[c].ravel()]
        ext = v.max(axis=0) - v.min(axis=0)
        out.append(dict(span=float(min(ext[0], ext[1])), length=float(max(ext[0], ext[1])),
                        z=float(v[:, 2].mean()), centre=v.mean(axis=0)))
    return out


def bed_fit(mesh) -> dict:
    """Best rotation of the part footprint on the P1S bed, BED_MARGIN at each edge,
    clear of the front-left area. Bed frame: u to the right, w to the rear, front-left corner at (0, 0)."""
    from shapely.geometry import Polygon, box as sbox
    from shapely.ops import unary_union
    from shapely import affinity
    up = mesh.faces[mesh.face_normals[:, 2] > 0.05]
    poly = unary_union([Polygon(mesh.vertices[f][:, :2]) for f in up]).buffer(0.01)
    side = BED - 2 * BED_MARGIN
    zone = sbox(0, 0, BED_EXCLUDE[0] + BED_MARGIN, BED_EXCLUDE[1] + BED_MARGIN)
    best = None
    for k in range(0, 1440):
        ang = k * 0.25
        p = affinity.rotate(poly, ang, origin=(0, 0))
        x0, y0, x1, y1 = p.bounds
        su, sw = side - (x1 - x0), side - (y1 - y0)
        if su < 0 or sw < 0:
            continue
        # translations that keep the part inside the bed; take the one farthest from the zone
        cand = None
        for fu in np.linspace(0, 1, 9):
            for fw in np.linspace(0, 1, 9):
                tu = BED_MARGIN - x0 + fu * su
                tw = BED_MARGIN - y0 + fw * sw
                d = affinity.translate(p, tu, tw).distance(zone)
                if cand is None or d > cand[0]:
                    cand = (d, tu, tw)
        score = (min(su, sw) if cand[0] > 0 else -1.0)
        if best is None or score > best["score"]:
            best = dict(score=score, angle=ang, spare=min(su, sw), zone_gap=cand[0], tu=cand[1], tw=cand[2],
                        poly=affinity.translate(p, cand[1], cand[2]))
    return best


def check(tower, bar, bar_nosup, coupon, mock, bar_printed, letters_ok) -> int:
    import trimesh
    c = Checker()

    print("\n=== 1. Solids and STL files ===")
    for name, s in [("tower r2", tower), ("camera bar r3", bar), ("camera bar r3 (print)", bar_printed), ("coupon", coupon)]:
        n = len(s.Solids())
        bb = s.BoundingBox()
        c.ok(s.isValid() and n == 1, f"{name}: valid={s.isValid()} solids={n}  "
             f"bbox x[{bb.xmin:.2f},{bb.xmax:.2f}] y[{bb.ymin:.2f},{bb.ymax:.2f}] z[{bb.zmin:.2f},{bb.zmax:.2f}]  "
             f"volume={s.Volume():.1f} mm^3")
    meshes = {}
    for f in (f"{BAR_NAME}.stl", f"{TOWER_NAME}.stl", "insert-test-coupon.stl"):
        m = trimesh.load(str(OUT_DIR / f))
        meshes[f] = m
        bodies = len(m.split(only_watertight=False))
        c.ok(m.is_watertight and bodies == 1, f"{f}: watertight={m.is_watertight}, bodies={bodies}, "
             f"triangles={len(m.faces)}")

    print("\n=== 2. Positions from the KiCad file (board turned 180 degrees) ===")
    print(f"      board edges (KiCad): x {BOARD['x0']:.2f} to {BOARD['x1']:.2f}, y {BOARD['y0']:.2f} to {BOARD['y1']:.2f}"
          f" -> {PCB_W:.2f} x {PCB_H:.2f} mm")
    c.ok(abs(PCB_W - 99.0) < 0.01 and abs(PCB_H - 99.0) < 0.01, f"board is {PCB_W:.2f} x {PCB_H:.2f} mm (revision N)")
    print(f"      board (world): x {PCB_X[0]:.2f} to {PCB_X[1]:.2f}, z {PCB_BOTTOM_Z:.2f} to {PCB_TOP_Z:.2f}, "
          f"rear face y = {PCB_BACK_Y:.2f}, front face y = {PCB_FRONT_Y:.2f}")
    print(f"      emitter rows: KiCad centre ({EMIT_KX:.2f}, {EMIT_KY:.2f}); {EMIT_FROM_TOP:.2f} mm below the "
          f"top edge of the turned board, {PCB_X[1] - PCB_W / 2 + EMIT_XZ[0]:.2f} mm from its left edge")
    c.ok(abs(EMIT_XZ[1] - LENS_HEIGHT) < 1e-9, f"emitter centre z = {EMIT_XZ[1]:.2f} = LENS_HEIGHT {LENS_HEIGHT:.2f}")
    rows = sorted({round(BOARD['fps'][r]['y'], 3) for r in EMITTER_REFS})
    print(f"      emitter rows at z = " + ", ".join(f"{k2w(0, y)[1]:.2f}" for y in rows))
    for i, (x, z) in enumerate(PCB_HOLES_XZ, 1):
        print(f"      H{i}: x = {x:7.2f}, z = {z:7.2f}")
    for i, (x, z) in enumerate(PADS_XZ, 1):
        print(f"      support pad {i}: x = {x:7.2f}, z = {z:7.2f}")
    ax, az = fp_xz(RADAR_REF)
    rp = [k2w(p["x"], p["y"]) for p in BOARD["fps"][RADAR_REF]["pads"] if p["kind"] == "thru_hole"]
    gp = [p for p in BOARD["fps"][RADAR_REF]["pads"] if p["kind"] == "smd"][0]
    bx, bz = k2w(gp["x"], gp["y"])
    print(f"      radar A1 (footprint turned {BOARD['fps'][RADAR_REF]['rot']:.0f} degrees): pin 1 x = {ax:.2f}; pin row "
          f"x = {min(q[0] for q in rp):.2f} to {max(q[0] for q in rp):.2f}, z = {az:.2f}; "
          f"module centre (antenna pad) x = {bx:.2f}, z = {bz:.2f}")
    for ref in ("J4", "J5", J1_REF):
        x, z = fp_xz(ref)
        print(f"      {ref}: x = {x:7.2f}, z = {z:7.2f} ({'right, camera A side' if x > 0 else 'left, camera B side'})")
    for ref, cam in JST_REFS.items():
        x, _ = fp_xz(ref)
        sx = CAMS[cam]
        c.ok(np.sign(x) == sx, f"{ref} (camera {cam}) is on the side of camera {cam}: x = {x:.2f}, "
             f"camera {cam} at x = {sx * BASELINE / 2:.0f}; the camera cables do not cross")
    xj1, _ = fp_xz(J1_REF)
    pads = [p for r in CTRL_ROWS for p in BOARD["fps"][r]["pads"]]
    xu, _ = k2w(max(p["x"] for p in pads), 0)
    c.ok(xj1 < 0 and xu < 0, f"USB sockets on the left edge: J1 x = {xj1:.2f}, controller USB end pin x = {xu:.2f}")

    print("\n=== 3. Strobe position (centre of the two emitter rows, on the front face of the board) ===")
    e = np.array([EMIT_XZ[0], PCB_FRONT_Y, EMIT_XZ[1]])
    oa, ob = optical_centre(CAMS["A"]), optical_centre(CAMS["B"])
    mid = (oa + ob) / 2
    print(f"      emitter centre (world): ({e[0]:.1f}, {e[1]:.1f}, {e[2]:.1f})")
    for name, o in (("camera A", oa), ("camera B", ob), ("centre of the baseline", mid)):
        d = e - o
        print(f"      relative to the optical centre of {name}: ({d[0]:.1f}, {d[1]:.1f}, {d[2]:.1f})")
    d = e - mid
    print(f"      -> {d[1]:.1f} mm behind the optical centres (+y is to the rear), {d[2]:.1f} mm above, "
          f"{d[0]:.1f} mm to the side")
    oc_alt_y = cam_origin(+1)[1] + (rot_matrix(+1) @ np.array([0, 0, OPTICAL_CENTRE_DEPTH_ALT]))[1]
    print(f"      (with the optical centre {OPTICAL_CENTRE_DEPTH_ALT} mm in front of the camera board, a calculation "
          f"of study 13.1: {e[1] - oc_alt_y:.1f} mm behind)")

    print("\n=== 4. Interference (must be < 0.01 mm^3) ===")
    pairs = [("tower", tower, "bar", bar)]
    for k in BOARD_PARTS:
        pairs.append(("tower", tower, k, mock[k]))
        pairs.append(("bar (no posts, no pads)" if k == "pcb_board" else "bar",
                      bar_nosup if k == "pcb_board" else bar, k, mock[k]))
        for cp in CAM_PARTS:
            pairs.append((cp, mock[cp], k, mock[k]))
    for cp in CAM_PARTS:
        pairs.append(("bar", bar, cp, mock[cp]))
        pairs.append(("tower", tower, cp, mock[cp]))
    worst = 0.0
    for an, a, bn, b in pairs:
        v = inter_vol(a, b)
        worst = max(worst, v) if v == v else float("nan")
        if not v < 0.01:
            c.ok(False, f"{an} x {bn}: {v:.4f} mm^3")
    c.ok(worst < 0.01, f"{len(pairs)} pairs, largest intersection {worst:.4f} mm^3")

    print("\n=== 5. Gaps around the board, its parts, its leads and the plugs ===")
    gaps = []
    for k in BOARD_PARTS:
        others = [("tower", tower), ("bar" if k != "pcb_board" else "bar (no posts, no pads)",
                                     bar if k != "pcb_board" else bar_nosup)]
        others += [(cp, mock[cp]) for cp in CAM_PARTS]
        for on, o in others:
            gaps.append((o.distance(mock[k]), k, on))
    gaps.sort()
    for g, k, on in gaps[:8]:
        print(f"      {k:15s} to {on:25s}: {g:7.2f} mm")
    g, k, on = gaps[0]
    c.ok(g >= MIN_GAP, f"smallest gap: {g:.2f} mm ({k} to {on}; must be >= {MIN_GAP})")
    gl = min(bar.distance(mock["pcb_leads"]), tower.distance(mock["pcb_leads"]))
    c.ok(gl >= MIN_GAP, f"leads behind the board to the bar or the tower: {gl:.2f} mm")
    lens_front = min(to_world(sx, (0, 0, CAM_LENS_TOP))[1] - (CAM_LENS_D / 2) * math.sin(math.radians(TOE))
                     for sx in CAMS.values())
    env_front = PCB_FRONT_Y - PCB_PARTS_H
    print(f"      front of the component envelope y = {env_front:.2f}, front face of the lenses y = {lens_front:.2f} "
          f"({env_front - lens_front:.2f} mm behind)")

    print("\n=== 6. Board supports and bar screws ===")
    for i, (x, z) in enumerate(PCB_HOLES_XZ, 1):
        probe = cyl_y(x, z, PCB_FRONT_Y - 1, PCB_BACK_Y + M3_INSERT_DEPTH - 0.05, 2.0)
        v = inter_vol(probe, bar)
        behind = bar.isInside(cq.Vector(x + 2.5, PCB_BACK_Y + 0.1, z), 1e-4)
        front = bar.isInside(cq.Vector(x + 2.5, PCB_BACK_Y - 0.1, z), 1e-4)
        blind = bar.isInside(cq.Vector(x, -1.0, z), 1e-4)
        c.ok(v < 0.01 and behind and not front and blind,
             f"post H{i} at (x={x:.2f}, z={z:.2f}): hole clear {v:.4f} mm^3, post at y={PCB_BACK_Y + 0.1:.1f}: {behind}, "
             f"at y={PCB_BACK_Y - 0.1:.1f}: {front}, hole blind at y=-1: {blind}")
    for i, (x, z) in enumerate(PADS_XZ, 1):
        behind = bar.isInside(cq.Vector(x, PCB_BACK_Y + 0.1, z), 1e-4)
        front = bar.isInside(cq.Vector(x, PCB_BACK_Y - 0.1, z), 1e-4)
        c.ok(behind and not front, f"support pad {i} at (x={x:.2f}, z={z:.2f}) touches the rear face of the board")
        # distance in the board plane from the pad edge to each through-hole pad (copper, or the lead box if larger)
        dmin, near = BIG, ""
        for ref, p in LEAD_PADS:
            px, pz = k2w(p["x"], p["y"])
            h = max(p["w"], p["h"], LEAD_PAD_MIN) / 2
            d = math.hypot(max(abs(x - px) - h, 0.0), max(abs(z - pz) - h, 0.0)) - PAD_D / 2
            if d < dmin:
                dmin, near = d, f"{ref} pin {p['name']}"
        c.ok(dmin >= PAD_LEAD_MIN, f"support pad {i}: {dmin:.2f} mm to the nearest through-hole pad or lead ({near}; "
             f"must be >= {PAD_LEAD_MIN:.1f})")
    for x, z in BAR_SCREWS_XZ:
        probe = cyl_y(x, z, 10.0, -6.4, 3.0)
        vt, vb = inter_vol(probe, tower), inter_vol(probe, bar)
        reach = cyl_y(x, z, WALL_T + 0.01, 200.0, SCREWDRIVER_D)
        vr = inter_vol(reach, tower)
        c.ok(vt < 0.01 and vb < 0.01 and vr < 0.01,
             f"bar screw at (x={x:+.0f}, z={z:.0f}): probe hits tower {vt:.4f}, bar {vb:.4f} mm^3; "
             f"free space {SCREWDRIVER_D:.0f} mm behind the wall: {vr:.4f} mm^3")
    sv = inter_vol(tower, box((-BIG, BIG), (-BIG, 0), (-BIG, BIG)).cut(box(BASE_X, BASE_Y, (0, BASE_T))))
    c.ok(sv < 0.01, f"the tower has nothing in front of the wall except the base: {sv:.4f} mm^3")

    print("\n=== 7. Cable-tie slots and loops ===")
    feats = ([("board post", s) for s in board_posts()] + [("support pad", s) for s in board_pads()]
             + [("bar screw pad", s) for s in bar_screw_pads()] + [("camera support", s) for s in camera_bosses()]
             + [("letter", s) for s in (make_letters() or [])])
    for name, s in tie_slot_boxes():
        bb = s.BoundingBox()
        d, fn = min((s.distance(f), n) for n, f in feats)
        thr = inter_vol(bar, box((bb.xmin + 0.5, bb.xmax - 0.5), (-BIG, BIG), (bb.zmin + 0.5, bb.zmax - 0.5)))
        rear = inter_vol(tower, box((bb.xmin, bb.xmax), (0, TIE_REAR_FREE), (bb.zmin, bb.zmax)))
        c.ok(d >= TIE_MIN_WALL and thr < 0.01 and rear < 0.01,
             f"slot {name:18s} x[{bb.xmin:7.2f},{bb.xmax:7.2f}] z[{bb.zmin:6.2f},{bb.zmax:6.2f}]: open {thr < 0.01}, "
             f"rear free of the tower {rear < 0.01}, nearest {fn} {d:.2f} mm")
    for x, y in BUNDLE_SLOTS + TIE_SLOTS:
        open_ = inter_vol(tower, box((x - 1, x + 1), (y - 1, y + 1), (-1, BASE_T + 1))) < 0.01
        c.ok(open_, f"base slot at (x={x:+.0f}, y={y:.0f}) is open")
    for z in LOOP_Z:
        t = box((LOOP_X - LOOP_W / 2 - 2, LOOP_X + LOOP_W / 2 + 2), (WALL_T + 0.2, WALL_T + TIE_SLOT_Y - 0.2),
                (z - TIE_SLOT_X / 2 + 0.2, z + TIE_SLOT_X / 2 - 0.2))
        v = inter_vol(tower, t)
        d = min(cyl_y(x, zz, WALL_T, 200, SCREWDRIVER_D).distance(t) for x, zz in BAR_SCREWS_XZ)
        c.ok(v < 0.01 and d > 1.0, f"loop at z = {z:.0f}: tunnel {TIE_SLOT_X:.0f} x {TIE_SLOT_Y:.0f} mm open ({v:.4f} mm^3), "
             f"{d:.1f} mm from the space of a screwdriver")

    print("\n=== 8. View of the cameras (pyramid to "
          f"{VIEW_RANGE / 1000:.0f} m, half angles {HALF_H:.2f} x {HALF_V:.2f} degrees) ===")
    parts = {"bar": bar, "tower": tower}
    parts.update({k: mock[k] for k in BOARD_PARTS})
    pts = {k: surface_points(s) for k, s in parts.items()}
    for depth in (OPTICAL_CENTRE_DEPTH, OPTICAL_CENTRE_DEPTH_ALT):
        for n, sx in CAMS.items():
            oc, cone = view_cone(sx, depth)
            vols = {k: inter_vol(cone, s) for k, s in parts.items()}
            margins = {k: cone_margin(p, oc, rot_matrix(sx)) for k, p in pts.items()}
            k = min(margins, key=margins.get)
            vmax = max(vols.values())
            c.ok(vmax < 0.01 and margins[k] > 0,
                 f"camera {n}, optical centre {depth:.1f} mm in front of the camera board: largest volume in the view "
                 f"{vmax:.4f} mm^3; smallest margin {margins[k]:.1f} degrees ({k})")

    print("\n=== 9. Camera mounts (the same as revision 2) ===")
    for n, sx in CAMS.items():
        for hx, hy in CAM_HOLES:
            probe = pose(local_cyl(hx, hy, CAM_BOARD_T + 1, -M2_INSERT_DEPTH + 0.05, 2.0), sx)
            v = inter_vol(probe, bar)
            p_in = to_world(sx, (hx + 2.5, hy, -0.1))
            p_out = to_world(sx, (hx + 2.5, hy, +0.1))
            ins = bar.isInside(cq.Vector(*p_in), 1e-4)
            out = bar.isInside(cq.Vector(*p_out), 1e-4)
            if not (v < 0.01 and ins and not out):
                c.ok(False, f"cam {n} hole ({hx:+.0f},{hy:+.0f}): probe hit {v:.4f} mm^3, boss behind: {ins}, in front: {out}")
    c.ok(True, "8 camera holes: hole clear, boss 0.1 mm behind the camera board, nothing 0.1 mm in front")
    v = cq.Vertex.makeVertex(3.0, 5.0, 7.0)
    for n, sx in CAMS.items():
        pv = pose(v, sx).Center()
        d = np.linalg.norm(np.array([pv.x, pv.y, pv.z]) - to_world(sx, (3, 5, 7)))
        c.ok(d < 1e-6, f"cam {n}: CAD pose matches matrix R (error {d:.2e} mm)")
    worst = max(to_world(sx, (hx, hy, -M2_INSERT_DEPTH))[1] + M2_INSERT_HOLE_D / 2
                for sx in CAMS.values() for hx, hy in CAM_HOLES)
    c.ok(worst < -1.0, f"M2 holes stay blind: deepest hole edge at y = {worst:.2f} (back face y = 0)")
    da, db = rot_matrix(CAMS["A"])[:, 2], rot_matrix(CAMS["B"])[:, 2]
    for n, sx in CAMS.items():
        oc, pb = optical_centre(sx), cam_origin(sx)
        print(f"      cam {n}: optical centre ({oc[0]:.3f}, {oc[1]:.3f}, {oc[2]:.3f}), "
              f"origin Pb ({pb[0]:.3f}, {pb[1]:.3f}, {pb[2]:.3f})")
    dist = np.linalg.norm(ob - oa)
    c.ok(abs(dist - BASELINE) < 1e-6, f"optical centre distance {dist:.3f} mm (E1)")
    w0 = oa - ob
    a_, b_, cc, d_, e_ = da @ da, da @ db, db @ db, da @ w0, db @ w0
    den = a_ * cc - b_ * b_
    s = (b_ * e_ - cc * d_) / den
    t = (a_ * e_ - b_ * d_) / den
    pa, pb = oa + s * da, ob + t * db
    gap = np.linalg.norm(pa - pb)
    cross = (pa + pb) / 2
    ahead = mid[1] - cross[1]
    c.ok(gap < 1e-6 and s > 0 and t > 0 and abs(ahead - CONVERGE_DIST) < 1e-6
         and abs(cross[0]) < 1e-6 and abs(cross[2] - LENS_HEIGHT) < 1e-6,
         f"optical axes cross at ({cross[0]:.3f}, {cross[1]:.3f}, {cross[2]:.3f}), "
         f"{ahead:.3f} mm in front of the centre of the baseline (E3); TOE = {TOE:.3f} deg")
    img_xa = rot_matrix(CAMS["A"]) @ np.array(IMAGE_X_LOCAL)
    e2 = (ob - oa) @ img_xa / BASELINE
    c.ok(e2 >= 0.9, f"E2: B on the +X side of A's image: {e2:.4f}")
    wall_in = BAR_X[1] - BAR_RIM_T
    h = CAM_BOARD / 2
    corner_x = max(abs(to_world(sx, (cx, cy, cz))[0]) for sx in CAMS.values()
                   for cx in (-h, h) for cy in (-h, h) for cz in (0.0, CAM_BOARD_T))
    c.ok(wall_in - corner_x > BOARD_WALL_MIN,
         f"camera board corner to end wall inner face: {wall_in - corner_x:.2f} mm (> {BOARD_WALL_MIN:.1f})")
    if R2_BAR_STEP.exists():
        r2 = cq.importers.importStep(str(R2_BAR_STEP)).val()
        # revision 2 print orientation: (x, y, z) -> (x, z - 130, -y); go back to the assembled position
        r2 = r2.translate(cq.Vector(0, 130.0, 0)).rotate((0, 0, 0), (1, 0, 0), 90.0)
        bb = r2.BoundingBox()
        diff = 0.0
        for sgn in (-1, 1):
            reg = box(sorted((sgn * 104.0, sgn * 151.0)), (-BIG, BIG), (-BIG, BIG))
            a3, a2 = bar.intersect(reg), r2.intersect(reg)
            diff += abs(a3.cut(a2).Volume()) + abs(a2.cut(a3).Volume())
        c.ok(diff < 0.05 and abs(bb.zmin - BAR_Z[0]) < 0.01 and abs(bb.ymax) < 0.01,
             f"camera ends (|x| >= 104) of revision 3 and of {R2_BAR_STEP.name}: difference {diff:.4f} mm^3 "
             f"(r2 placed at z[{bb.zmin:.2f},{bb.zmax:.2f}], y max {bb.ymax:.2f})")
    else:
        c.ok(False, f"{R2_BAR_STEP.name} not found: cannot compare the camera mounts")

    print("\n=== 10. Print ===")
    bb = bar_printed.BoundingBox()
    print(f"      camera bar print box {bb.xlen:.2f} x {bb.ylen:.2f} x {bb.zlen:.2f}; letters engraved: {letters_ok}")
    fit = bed_fit(meshes[f"{BAR_NAME}.stl"])
    c.ok(fit is not None and fit["score"] >= 0,
         f"P1S bed ({BED:.0f} mm, margin {BED_MARGIN:.0f} mm, front-left area {BED_EXCLUDE[0]:.0f} x {BED_EXCLUDE[1]:.0f} mm): "
         f"camera bar fits turned {fit['angle']:.2f} degrees; spare {fit['spare']:.2f} mm; "
         f"{fit['zone_gap']:.1f} mm from the front-left area (with its margin)")
    if fit is not None:
        x0, y0, x1, y1 = fit["poly"].bounds
        cen = fit["poly"].centroid
        print(f"      position on the bed (u right, w rear, front-left corner = 0): u {x0:.1f} to {x1:.1f}, "
              f"w {y0:.1f} to {y1:.1f}, centroid ({cen.x:.1f}, {cen.y:.1f})")
        # where do the camera A end and the central plate point?
        from shapely import affinity
        from shapely.geometry import Point
        # print frame: X = x, Y = z - (centre of the z range of the bar)
        yc = (CENTRE_Z0 + BAR_Z[1]) / 2

        def on_bed(x, z):
            q = affinity.translate(affinity.rotate(Point(x, z - yc), fit["angle"], origin=(0, 0)), fit["tu"], fit["tw"])
            return f"({q.x:.0f}, {q.y:.0f})"
        print(f"      on the bed: camera A end {on_bed(BAR_X[1], LENS_HEIGHT)}, camera B end {on_bed(BAR_X[0], LENS_HEIGHT)}, "
              f"bottom of the central plate {on_bed(0, CENTRE_Z0)}")
    bt = tower.BoundingBox()
    c.ok(abs(bt.xlen - 110) < 0.05 and abs(bt.ylen - 110) < 0.05 and abs(bt.zlen - 151) < 0.05 and abs(bt.zmin) < 0.01,
         f"tower box {bt.xlen:.2f} x {bt.ylen:.2f} x {bt.zlen:.2f}; on the bed with the base down: "
         f"spare {BED - 2 * BED_MARGIN - max(bt.xlen, bt.ylen):.1f} mm")
    c.ok(abs(tower.Volume() - TOWER_VOLUME) < 0.5,
         f"tower volume {tower.Volume():.1f} mm^3 (must be {TOWER_VOLUME:.1f} +/- 0.5)")
    for f, m in meshes.items():
        regs = overhangs(m)
        big = [r for r in regs if r["span"] >= BRIDGE_MAX]
        smax = max((r["span"] for r in regs), default=0.0)
        c.ok(not big, f"{f}: {len(regs)} downward areas steeper than {OVERHANG_LIMIT:.0f} degrees from the vertical, "
             f"all bridges; longest bridge {smax:.2f} mm (< {BRIDGE_MAX:.0f})")
        for r in regs:
            print(f"      {'TOO LONG ' if r['span'] >= BRIDGE_MAX else ''}area at ({r['centre'][0]:.1f}, "
                  f"{r['centre'][1]:.1f}, {r['centre'][2]:.1f}): bridge {r['span']:.2f} mm, length {r['length']:.2f} mm")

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

    stl(tower, f"{TOWER_NAME}.stl")
    step(tower, f"{TOWER_NAME}.step")
    stl(bar_printed, f"{BAR_NAME}.stl")
    step(bar_printed, f"{BAR_NAME}.step")
    stl(coupon, "insert-test-coupon.stl")

    asm = cq.Assembly(name="enclosure-v1")
    asm.add(tower, name="tower_r2", color=cq.Color(0.95, 0.55, 0.15))
    asm.add(bar, name="camera_bar_r3", color=cq.Color(0.95, 0.55, 0.15))
    asm.add(mock["pcb_board"], name="pcb_board", color=cq.Color(0.1, 0.55, 0.2))
    asm.add(mock["pcb_envelope"], name="pcb_envelope", color=cq.Color(0.6, 0.8, 0.6, 0.3))
    asm.add(mock["pcb_leads"], name="pcb_leads", color=cq.Color(0.8, 0.7, 0.2))
    for k in ("usb_J1", "usb_controller", "plug_J4", "plug_J5"):
        asm.add(mock[k], name=k, color=cq.Color(0.5, 0.5, 0.55, 0.5))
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
             (mock["pcb_leads"], (0.85, 0.75, 0.2), 1.0)]
    for k in ("usb_J1", "usb_controller", "plug_J4", "plug_J5"):
        items.append((mock[k], (0.45, 0.45, 0.55), 0.45))
    for n in CAMS:
        items.append((mock[f"cam{n}_board"], (0.12, 0.12, 0.15), 1.0))
        items.append((mock[f"cam{n}_lens"], (0.25, 0.25, 0.3), 1.0))
        items.append((mock[f"cam{n}_conn"], (0.85, 0.85, 0.85), 1.0))
    actors = []
    for shape, col, op in items:
        pd = poly(shape)
        m = vtk.vtkPolyDataMapper()
        m.SetInputData(pd)
        a = vtk.vtkActor()
        a.SetMapper(m)
        a.GetProperty().SetColor(*col)
        a.GetProperty().SetOpacity(op)
        a.GetProperty().SetSpecular(0.15)
        actors.append(a)
        # edge outlines
        fe = vtk.vtkFeatureEdges()
        fe.SetInputData(pd)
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
    print(f"TOE = {TOE:.3f} deg; board top z = {PCB_TOP_Z:.2f}, bottom z = {PCB_BOTTOM_Z:.2f}; posts (x, z): "
          + ", ".join(f"({x:.2f}, {z:.2f})" for x, z in PCB_HOLES_XZ))
    tower = make_tower()
    bar, letters_ok = make_bar()
    bar_nosup, _ = make_bar(supports=False)
    coupon = make_coupon()
    mock = make_mockups()
    bar_printed = bar_print_orient(bar)
    export_all(tower, bar, bar_printed, coupon, mock)
    if "--render" in sys.argv:
        render(tower, bar, mock)
    fails = check(tower, bar, bar_nosup, coupon, mock, bar_printed, letters_ok)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
