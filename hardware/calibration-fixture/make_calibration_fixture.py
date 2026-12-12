#!/usr/bin/env python3
"""Make the print files for the FlopShot calibration fixture (task V3-T3, issue #77).

The calibration fixture is one printed part. It holds four golf balls
B1 to B4 at known positions. The user puts it on the mat at the tee position
and points its sight line at the target. The dimensions come from the
calibration fixture specification (software/docs/calibration-fixture-spec.md).
The comments give the section of that document for each value.

Run:  python3 make_calibration_fixture.py            (build, export, check)
      python3 make_calibration_fixture.py --render   (also write PNG renders)
Needs: cadquery, trimesh, numpy. VTK (comes with cadquery) for --render.

All dimensions are in millimetres. Coordinates are the fixture frame
(specification, section 4; vision-frames.md, section 6):
+X along the sight line to the target, +Y away from the unit, +Z up.
Z = 0 is the bottom face. The origin is directly below the centre of B1.
This is also the print orientation: bottom face on the bed, fixture X
along the printer X.
"""

from __future__ import annotations

import json
import math
import subprocess
import sys
from pathlib import Path

import numpy as np
import cadquery as cq

# --------------------------------------------------------------------------
# PARAMETERS
# --------------------------------------------------------------------------
# Balls (section 5.1, section 8.1)
BALL_R = 21.335                    # radius of the mock ball, 42.67 mm diameter (section 8.1)
BALL_CENTRES = {                   # design centres (section 5.1)
    "B1": (0.0, 0.0, 32.0),
    "B2": (130.0, 0.0, 32.0),
    "B3": (35.0, 80.0, 90.0),
    "B4": (95.0, 80.0, 115.0),
}

# Base (section 11.1)
BASE_X = (-40.0, 170.0)
BASE_Y = (-30.0, 110.0)
BASE_T = 8.0                       # thickness, Z from 0 to 8
BASE_CORNER_R = 5.0                # radius of the four vertical corner edges

# Seats, pedestals and posts (section 8.1, section 11.1)
SEAT_OUTER_D = 22.0                # diameter of each pedestal and post
SEAT_TOP_Z = {"B1": 12.80, "B2": 12.80, "B3": 70.80, "B4": 95.80}
POSTS = ("B3", "B4")               # these have a fillet at the base; B1 and B2 are pedestals
POST_FILLET_R = 4.0                # fillet at the base of the posts (section 11.1)
SEAT_HOLE_D = 18.0                 # hole in the top face (section 8.1)
SEAT_HOLE_DEPTH = 4.0              # (section 8.1)
SEAT_CHAMFER = 0.3                 # 0.3 x 45 degrees at the top edge (section 8.1)
CONTACT_R = SEAT_HOLE_D / 2 + SEAT_CHAMFER   # 9.3, contact circle radius rc (section 8.1)
SEAT_SPACE_MIN = 2.0               # space under the ball inside the hole, minimum (section 8.1)

# Sights (section 9.1)
REAR_SIGHT_X = (-37.5, -34.5)      # plate at X = -36
FRONT_SIGHT_X = (164.5, 167.5)     # plate at X = 166
SIGHT_Y = (-5.0, 5.0)
REAR_SIGHT_TOP_Z = 66.0
NOTCH_W = 2.0                      # rectangular notch at the top of the rear sight
NOTCH_DEPTH = 4.0                  # bottom of the notch at Z = 62.0
FRONT_PLATE_TOP_Z = 56.0           # front plate full width to Z = 56
BLADE_W = 1.6                      # then a blade, centred on Y = 0
SIGHT_LINE_Z = 62.0                # notch bottom and blade top
SIGHT_LENGTH = 202.0               # (section 9.1)
SIGHT_BALL_GAP_MIN = 13.0          # sights to the nearest ball in X (section 7.2)

# V-notches for the reference point (section 4, section 11.1)
VNOTCH_X = 0.0
VNOTCH_DEPTH = 2.0
VNOTCH_ANGLE = 90.0                # included angle, degrees

# Pocket for a bought circular spirit level (section 10)
# The vial is not chosen. First values for a vial of 15 mm x 8 mm.
SPIRIT_LEVEL_VIAL_D = 15.0
SPIRIT_LEVEL_VIAL_H = 8.0
SPIRIT_LEVEL_POCKET_D = SPIRIT_LEVEL_VIAL_D + 0.5   # 15.5 for the 15.0 mm vial. Test the fit of the vial.
SPIRIT_LEVEL_POCKET_DEPTH = 6.0    # from the top face of the base: 2 mm of floor stays
SPIRIT_LEVEL_XY = (65.0, -18.0)    # centre (section 10)
SPIRIT_LEVEL_POCKET_D_MAX = 16.0   # (section 7.2, section 10)
SPIRIT_LEVEL_TOP_Z_MAX = 14.0      # top of the vial (section 10)
POCKET_FLOOR_MIN = 2.0

# Engraved marks on the top face of the base (section 7.2, section 11.1)
MARK_DEPTH = 0.6
FONT_PATH = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
FONT_PER_CAP = 1.37                # font size / cap height for DejaVu Sans Bold
# Material between two adjacent letters of a mark: 0.8 mm or more, so that the
# printer can make the wall between the two engraved letters. The script adds
# the same extra space after each letter of a mark until the smallest gap is
# MARK_LETTER_GAP_MIN + MARK_LETTER_GAP_MARGIN or more.
MARK_LETTER_GAP_MIN = 0.8
MARK_LETTER_GAP_MARGIN = 0.1
MARK_TRACKING_STEP = 0.05          # step of the extra space (mm)
BALL_LABEL_CAP = 6.0
# Labels are outside the shadow of the balls (radius 21.335 around each axis), so
# that they can be read from above with the balls installed.
BALL_LABELS = {"B1": (-24.0, 22.0), "B2": (154.0, 22.0), "B3": (35.0, 52.0), "B4": (95.0, 52.0)}
TARGET_TEXT_XY = (70.0, 38.0)
TARGET_TEXT_CAP = 6.0
ARROW_X = (20.0, 137.0)            # tail to tip
ARROW_Y = 30.0
ARROW_SHAFT_W = 1.6
ARROW_HEAD_L = 12.0
ARROW_HEAD_W = 12.0
UNIT_TEXT_XY = (96.0, -22.0)       # "UNIT SIDE" along the near edge
UNIT_TEXT_CAP = 5.0
ID_FRAME_X = (118.0, 162.0)        # frame where the user writes the fixture_id
ID_FRAME_Y = (74.0, 94.0)
ID_FRAME_LINE_W = 1.0
ID_TEXT_XY = (140.0, 100.0)
ID_TEXT_CAP = 4.0
MARK_CLEARANCE_MIN = 1.0           # marks to the other features

# Round shapes that can look like a ball (section 7.2)
BALL_LIKE_D = (20.0, 80.0)

# Print (section 11.3)
PRINT_HEIGHT = 95.8                # post of B4 (section 11.1)
BEDS = {"256 x 256": (256.0, 256.0), "220 x 220": (220.0, 220.0)}

# Check values
POS_TOL = 0.01                     # ball centre from the modelled seat (mm)
# Known conflicts of the specification (README, "Conflicts with the specification").
# These checks print KNOWN, not FAIL, only if the measured value is this value.
KNOWN_SEAT_SPACE = 1.866           # space under the ball, section 8.1 (item 1)
KNOWN_SEAT_SPACE_TOL = 0.005
KNOWN_STRAIGHT = 200.0             # straight length of the near edge, section 9.2 against 11.1 (item 2)
KNOWN_STRAIGHT_TOL = 0.01
OVERLAP_MAX = 0.5                  # ball and body: numerical noise only (mm^3)

# Export and renders
STL_TOL = 0.01
STL_ANG_TOL = 0.05
SIGHT_EYE_DZ = 5.5                 # eye above the sight line in the sight render (mm)
RENDER_W = 1400
RENDER_H = 1000
BODY_COLOUR = (0.20, 0.20, 0.22)
EDGE_COLOUR = (0.55, 0.55, 0.58)
BALL_COLOUR = (0.97, 0.97, 0.95)

OUT_DIR = Path(__file__).resolve().parent
BIG = 1000.0


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------
def box(x, y, z) -> cq.Solid:
    """Axis-aligned box from (min, max) ranges."""
    return cq.Solid.makeBox(x[1] - x[0], y[1] - y[0], z[1] - z[0], cq.Vector(x[0], y[0], z[0]))


def fuse(*shapes) -> cq.Shape:
    out = shapes[0]
    for s in shapes[1:]:
        out = out.fuse(s)
    return out.clean()


def xy_prism(pts, z0, z1) -> cq.Solid:
    """Prism from an (x, y) polygon, from z0 to z1."""
    return cq.Workplane("XY", origin=(0, 0, z0)).polyline(pts).close().extrude(z1 - z0).val()


def letter_solids(tool: cq.Shape) -> list:
    """The letters of a text tool (one solid for each letter), from left to right."""
    return sorted(tool.Solids(), key=lambda s: tight_bbox(s).xmin)


def letter_gaps(tool: cq.Shape) -> list[float]:
    """Smallest distance between each two adjacent letters of a text tool (mm)."""
    sols = letter_solids(tool)
    return [sols[i].distance(sols[i + 1]) for i in range(len(sols) - 1)]


def text_tool(txt: str, xy, cap: float) -> cq.Shape:
    """Engraving tool for a text, read from above (+Z) along +X.

    The letters come from the font layout. Then the script adds the same extra
    space after each letter until the smallest gap between two adjacent letters
    is MARK_LETTER_GAP_MIN + MARK_LETTER_GAP_MARGIN or more. The text stays
    centred on xy in X. The Y positions of the letters do not change."""
    if not Path(FONT_PATH).is_file():
        raise SystemExit(f"ERROR: the font file {FONT_PATH} is not found. The script does not use a "
                         "default font, because FONT_PER_CAP and the letter gaps are for this font. "
                         "Install the font (DejaVu Sans Bold) or set FONT_PATH.")
    z0 = BASE_T - MARK_DEPTH
    wp = cq.Workplane("XY", origin=(xy[0], xy[1], z0))
    raw = wp.text(txt, cap * FONT_PER_CAP, MARK_DEPTH + 1.0, halign="center", valign="center",
                  combine=False, fontPath=FONT_PATH).val()
    sols = letter_solids(raw)
    n_letters = len(txt.replace(" ", ""))
    if len(sols) != n_letters:
        raise ValueError(f"text {txt!r}: {len(sols)} solids, expected one for each of the {n_letters} letters")
    target = MARK_LETTER_GAP_MIN + MARK_LETTER_GAP_MARGIN
    track = 0.0
    while True:
        moved = [s.translate(cq.Vector(i * track, 0, 0)) for i, s in enumerate(sols)]
        tool = cq.Compound.makeCompound(moved)
        if len(sols) < 2 or min(letter_gaps(tool)) >= target:
            break
        track += MARK_TRACKING_STEP
        if track > cap:
            raise ValueError(f"text {txt!r}: cannot get a gap of {target} mm between the letters")
    shift = xy[0] - (tight_bbox(tool).xmin + tight_bbox(tool).xmax) / 2
    tool = tool.translate(cq.Vector(shift, 0, 0))
    TEXT_TRACKING[txt] = track
    return tool


TEXT_TRACKING: dict[str, float] = {}   # extra space after each letter (mm), filled by text_tool


# --------------------------------------------------------------------------
# Features (each one is a separate solid, so that the checks can use it)
# --------------------------------------------------------------------------
def make_base() -> cq.Shape:
    b = (cq.Workplane("XY").box(BASE_X[1] - BASE_X[0], BASE_Y[1] - BASE_Y[0], BASE_T, centered=False)
         .translate((BASE_X[0], BASE_Y[0], 0)).edges("|Z").fillet(BASE_CORNER_R).val())
    return b


def make_support(name: str) -> cq.Shape:
    """Pedestal (B1, B2) or post with a base fillet (B3, B4), without the seat hole."""
    x, y, _ = BALL_CENTRES[name]
    r = SEAT_OUTER_D / 2
    top = SEAT_TOP_Z[name]
    if name not in POSTS:
        return cq.Solid.makeCylinder(r, top - BASE_T, cq.Vector(x, y, BASE_T))
    f = POST_FILLET_R
    # Profile in the (radius, z) plane, turned about the post axis. The fillet
    # is a concave quarter circle with its centre at (r + f, BASE_T + f).
    prof = (cq.Workplane("XZ").moveTo(0, BASE_T).lineTo(r + f, BASE_T)
            .radiusArc((r, BASE_T + f), f).lineTo(r, top).lineTo(0, top).close())
    solid = prof.revolve(360, (0, 0, 0), (0, 1, 0)).val()
    return solid.translate(cq.Vector(x, y, 0))


def make_seat_tool(name: str) -> cq.Shape:
    """Hole of 18.0 diameter, 4.0 deep, with a 0.3 x 45 degree chamfer (section 8.1)."""
    x, y, _ = BALL_CENTRES[name]
    top = SEAT_TOP_Z[name]
    hole = cq.Solid.makeCylinder(SEAT_HOLE_D / 2, SEAT_HOLE_DEPTH + 1.0, cq.Vector(x, y, top - SEAT_HOLE_DEPTH))
    eps = 0.5                       # the cone starts above the top face, so the cut is clean
    cone = cq.Solid.makeCone(CONTACT_R + eps, SEAT_HOLE_D / 2, SEAT_CHAMFER + eps,
                             cq.Vector(x, y, top + eps), cq.Vector(0, 0, -1))
    return hole.fuse(cone)


def make_rear_sight() -> cq.Shape:
    plate = box(REAR_SIGHT_X, SIGHT_Y, (BASE_T - 0.5, REAR_SIGHT_TOP_Z))
    notch = box((REAR_SIGHT_X[0] - 1, REAR_SIGHT_X[1] + 1), (-NOTCH_W / 2, NOTCH_W / 2),
                (REAR_SIGHT_TOP_Z - NOTCH_DEPTH, REAR_SIGHT_TOP_Z + 1))
    return plate.cut(notch)


def make_front_sight() -> cq.Shape:
    plate = box(FRONT_SIGHT_X, SIGHT_Y, (BASE_T - 0.5, FRONT_PLATE_TOP_Z))
    blade = box(FRONT_SIGHT_X, (-BLADE_W / 2, BLADE_W / 2), (FRONT_PLATE_TOP_Z - 0.5, SIGHT_LINE_Z))
    return plate.fuse(blade).clean()


def make_vnotch_tools() -> list[cq.Shape]:
    """Two V-notches at X = 0, through the full thickness of the base."""
    half = VNOTCH_DEPTH * math.tan(math.radians(VNOTCH_ANGLE / 2))
    ext = 1.0                       # tool goes 1 mm outside the edge
    w_out = half * (VNOTCH_DEPTH + ext) / VNOTCH_DEPTH
    tools = []
    for edge, sgn in ((BASE_Y[0], +1), (BASE_Y[1], -1)):
        apex = edge + sgn * VNOTCH_DEPTH
        out = edge - sgn * ext
        pts = [(VNOTCH_X, apex), (VNOTCH_X + w_out, out), (VNOTCH_X - w_out, out)]
        tools.append(xy_prism(pts, -1.0, BASE_T + 1.0))
    return tools


def make_pocket_tool() -> cq.Shape:
    x, y = SPIRIT_LEVEL_XY
    return cq.Solid.makeCylinder(SPIRIT_LEVEL_POCKET_D / 2, SPIRIT_LEVEL_POCKET_DEPTH + 1.0,
                                 cq.Vector(x, y, BASE_T - SPIRIT_LEVEL_POCKET_DEPTH))


def make_mark_tools() -> tuple[dict[str, cq.Shape], str | None]:
    """Engraving tools. Returns (tools, error text or None)."""
    z0, z1 = BASE_T - MARK_DEPTH, BASE_T + 1.0
    tools: dict[str, cq.Shape] = {}
    # arrow along +X: shaft and head
    x0, x1 = ARROW_X
    shaft = box((x0, x1 - ARROW_HEAD_L + 0.5), (ARROW_Y - ARROW_SHAFT_W / 2, ARROW_Y + ARROW_SHAFT_W / 2), (z0, z1))
    head = xy_prism([(x1, ARROW_Y), (x1 - ARROW_HEAD_L, ARROW_Y + ARROW_HEAD_W / 2),
                     (x1 - ARROW_HEAD_L, ARROW_Y - ARROW_HEAD_W / 2)], z0, z1)
    tools["arrow"] = shaft.fuse(head).clean()
    # frame for the fixture_id
    fx, fy, w = ID_FRAME_X, ID_FRAME_Y, ID_FRAME_LINE_W
    outer = box(fx, fy, (z0, z1))
    inner = box((fx[0] + w, fx[1] - w), (fy[0] + w, fy[1] - w), (z0 - 1, z1 + 1))
    tools["id_frame"] = outer.cut(inner)
    try:
        for name, xy in BALL_LABELS.items():
            tools[f"label_{name}"] = text_tool(name, xy, BALL_LABEL_CAP)
        tools["text_TARGET"] = text_tool("TARGET", TARGET_TEXT_XY, TARGET_TEXT_CAP)
        tools["text_UNIT_SIDE"] = text_tool("UNIT SIDE", UNIT_TEXT_XY, UNIT_TEXT_CAP)
        tools["text_FIXTURE_ID"] = text_tool("FIXTURE ID", ID_TEXT_XY, ID_TEXT_CAP)
        for k, t in tools.items():
            if not t.isValid() or t.Volume() <= 0:
                return tools, f"text tool {k} is not valid"
    except Exception as e:  # noqa: BLE001  (SystemExit for a missing font is not caught)
        return tools, f"text failed: {e}"
    return tools, None


_MARK_TEXT = {f"label_{n}": n for n in BALL_CENTRES}
_MARK_TEXT.update({"text_TARGET": "TARGET", "text_UNIT_SIDE": "UNIT SIDE", "text_FIXTURE_ID": "FIXTURE ID"})


def make_ball(name: str) -> cq.Shape:
    return cq.Solid.makeSphere(BALL_R, cq.Vector(*BALL_CENTRES[name]), angleDegrees1=-90, angleDegrees2=90)


# --------------------------------------------------------------------------
# Part
# --------------------------------------------------------------------------
def build():
    f = {
        "base": make_base(),
        "supports": {n: make_support(n) for n in BALL_CENTRES},
        "seats": {n: make_seat_tool(n) for n in BALL_CENTRES},
        "rear_sight": make_rear_sight(),
        "front_sight": make_front_sight(),
        "vnotches": make_vnotch_tools(),
        "pocket": make_pocket_tool(),
    }
    f["marks"], f["mark_error"] = make_mark_tools()
    body = fuse(f["base"], *f["supports"].values(), f["rear_sight"], f["front_sight"])
    for t in f["seats"].values():
        body = body.cut(t)
    for t in f["vnotches"]:
        body = body.cut(t)
    body = body.cut(f["pocket"]).clean()
    f["body_no_marks"] = body
    for t in f["marks"].values():
        body = body.cut(t)
    body = body.clean()
    if isinstance(body, cq.Compound) and len(body.Solids()) == 1:
        body = body.Solids()[0]
    f["body"] = body
    f["balls"] = {n: make_ball(n) for n in BALL_CENTRES}
    return f


# --------------------------------------------------------------------------
# Checks
# --------------------------------------------------------------------------
class Checker:
    def __init__(self):
        self.fails = []
        self.known = []

    def ok(self, cond: bool, msg: str):
        print(("PASS  " if cond else "FAIL  ") + msg)
        if not cond:
            self.fails.append(msg)

    def ok_or_known(self, cond: bool, value: float, known_value: float, tol: float, section: str, msg: str):
        """PASS if cond. Else KNOWN if value is the value of a known conflict of the
        specification (known_value +/- tol), else FAIL. A KNOWN line does not
        make the exit status non-zero."""
        if cond:
            self.ok(True, msg)
        elif abs(value - known_value) <= tol:
            line = (f"{msg} -- known conflict of the specification ({section}): measured {value:.4f}, "
                    f"expected conflict value {known_value} +/- {tol}")
            print("KNOWN " + line)
            self.known.append(line)
        else:
            self.ok(False, f"{msg} -- not the value of the known conflict ({section}: {known_value} +/- {tol})")


def tight_bbox(s: cq.Shape) -> cq.BoundBox:
    """Exact bounding box from the geometry, not from the mesh (BoundingBox() can add a margin)."""
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib
    b = Bnd_Box()
    BRepBndLib.AddOptimal_s(s.wrapped, b, False, False)
    return cq.BoundBox(b)


def inter_vol(a: cq.Shape, b: cq.Shape) -> float:
    try:
        return abs(a.intersect(b).Volume())
    except Exception:  # noqa: BLE001
        return float("nan")


_CLASSIFIERS: dict[int, object] = {}


def inside(s: cq.Shape, p) -> bool:
    """True if point p is inside s or on its surface. One classifier for each shape (fast)."""
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.gp import gp_Pnt
    from OCP.TopAbs import TopAbs_IN, TopAbs_ON
    k = id(s)
    if k not in _CLASSIFIERS:
        _CLASSIFIERS[k] = (s, BRepClass3d_SolidClassifier(s.wrapped))
    cl = _CLASSIFIERS[k][1]
    cl.Perform(gp_Pnt(*map(float, p)), 1e-7)
    return cl.State() in (TopAbs_IN, TopAbs_ON)


def boundary(s: cq.Shape, a, b, n: int = 50) -> np.ndarray:
    """Point on the surface of s between point a and point b (bisection).
    a and b must have a different inside state."""
    a, b = np.asarray(a, float), np.asarray(b, float)
    sa = inside(s, a)
    if sa == inside(s, b):
        return np.array([np.nan] * 3)
    for _ in range(n):
        m = (a + b) / 2
        if inside(s, m) == sa:
            a = m
        else:
            b = m
    return (a + b) / 2


def circle_of(e: cq.Edge):
    """(centre, radius) of a circular edge."""
    c = e._geomAdaptor().Circle()
    loc = c.Location()
    return np.array([loc.X(), loc.Y(), loc.Z()]), c.Radius()


def circular_edges(s: cq.Shape):
    """Circular edges of s, merged by centre and radius: list of (centre, diameter, count)."""
    out = []
    for e in s.Edges():
        if e.geomType() != "CIRCLE":
            continue
        c, r = circle_of(e)
        for item in out:
            if np.linalg.norm(item[0] - c) < 1e-4 and abs(item[1] - 2 * r) < 1e-4:
                item[2] += 1
                break
        else:
            out.append([c, 2 * r, 1])
    return sorted(out, key=lambda t: (round(t[1], 3), t[0][2], t[0][0], t[0][1]))


def check(f) -> list[str]:
    c = Checker()
    body = f["body"]
    balls = f["balls"]

    print("\n=== 1. Solid ===")
    n = len(body.Solids())
    bb = tight_bbox(body)
    c.ok(body.isValid() and n == 1, f"body: valid={body.isValid()} solids={n}")
    print(f"      bounding box x[{bb.xmin:.3f}, {bb.xmax:.3f}] y[{bb.ymin:.3f}, {bb.ymax:.3f}] "
          f"z[{bb.zmin:.3f}, {bb.zmax:.3f}] = {bb.xlen:.3f} x {bb.ylen:.3f} x {bb.zlen:.3f} mm")
    c.ok(abs(bb.xlen - 210) < 0.01 and abs(bb.ylen - 140) < 0.01 and abs(bb.zlen - PRINT_HEIGHT) < 0.01
         and abs(bb.zmin) < 1e-6, f"bounding box is 210 x 140 x {PRINT_HEIGHT} (section 11.1), bottom at Z = 0")
    print(f"      volume {body.Volume():.1f} mm^3 ({body.Volume() / 1000:.1f} cm^3)")
    try:
        import trimesh
        m = trimesh.load(str(OUT_DIR / "calibration-fixture.stl"))
        c.ok(m.is_watertight and m.is_winding_consistent,
             f"STL: watertight={m.is_watertight}, winding consistent={m.is_winding_consistent}, "
             f"{len(m.faces)} triangles, mesh volume {m.volume:.1f} mm^3 "
             f"(solid {body.Volume():.1f}, difference {m.volume - body.Volume():+.1f})")
    except Exception as e:  # noqa: BLE001
        c.ok(False, f"STL check failed: {e}")

    print("\n=== 2. Ball centres from the modelled seats (section 5.1, section 8.1) ===")
    edges = circular_edges(body)
    seat_meas = {}
    for name, (x, y, z) in BALL_CENTRES.items():
        cand = [(cc, d) for cc, d, _ in edges
                if math.hypot(cc[0] - x, cc[1] - y) < 0.05 and abs(d / 2 - CONTACT_R) < 0.2]
        if not cand:
            c.ok(False, f"{name}: no contact circle edge found in the solid")
            continue
        cc, d = max(cand, key=lambda t: t[0][2])          # highest circle near r = 9.3: the chamfer outer edge
        rc = d / 2
        # top face from a probe of the solid: between the contact circle and the outer diameter
        r_probe = (CONTACT_R + SEAT_OUTER_D / 2) / 2
        top = boundary(body, (x + r_probe, y, cc[2] - 1), (x + r_probe, y, cc[2] + 1))[2]
        # hole floor from a probe on the axis
        floor = boundary(body, (x, y, top - SEAT_HOLE_DEPTH - 1), (x, y, top - 1))[2]
        # radius of the hole from a probe 2 mm below the top face
        hole_r = boundary(body, (x, y, top - 2), (x + SEAT_OUTER_D / 2 - 0.2, y, top - 2))[0] - x
        zc = top + math.sqrt(BALL_R ** 2 - rc ** 2)
        pc = np.array([cc[0], cc[1], zc])
        err = np.linalg.norm(pc - np.array([x, y, z]))
        seat_meas[name] = dict(top=top, rc=rc, floor=floor, centre=pc, hole_r=hole_r, edge_z=cc[2])
        c.ok(err <= POS_TOL,
             f"{name}: top face Z {top:.4f} (edge Z {cc[2]:.4f}), contact circle r {rc:.4f}, hole r {hole_r:.4f}, "
             f"floor Z {floor:.4f} -> ball centre ({pc[0]:.4f}, {pc[1]:.4f}, {pc[2]:.4f}), "
             f"design ({x}, {y}, {z}), error {err:.4f} mm")

    print("\n=== 3. Mock balls against the body ===")
    for name, ball in balls.items():
        v = inter_vol(ball, body)
        big = cq.Solid.makeSphere(BALL_R + 0.05, cq.Vector(*BALL_CENTRES[name]), angleDegrees1=-90, angleDegrees2=90)
        vb = inter_vol(big, body)
        c.ok(v < OVERLAP_MAX and vb > 0,
             f"{name}: common volume with the body {v:.4f} mm^3 (< {OVERLAP_MAX}); "
             f"ball 0.05 mm larger: {vb:.4f} mm^3 (> 0: the ball sits on the seat, it does not float)")
    others = {"rear sight": f["rear_sight"], "front sight": f["front_sight"]}
    for name, ball in balls.items():
        dists = {k: ball.distance(s) for k, s in others.items()}
        for o, s in f["supports"].items():
            if o != name:
                dists[f"support of {o}"] = ball.distance(s)
        for o, b2 in balls.items():
            if o != name:
                dists[f"ball {o}"] = ball.distance(b2)
        k_min = min(dists, key=dists.get)
        c.ok(all(v > 0.5 for v in dists.values()),
             f"{name}: nearest other feature {k_min} at {dists[k_min]:.2f} mm; "
             + ", ".join(f"{k} {v:.1f}" for k, v in dists.items()))

    print("\n=== 4. Space under the ball inside the hole (section 8.1: 2 mm or more) ===")
    for name, m in seat_meas.items():
        bottom = m["centre"][2] - BALL_R
        space = bottom - m["floor"]
        c.ok_or_known(space >= SEAT_SPACE_MIN, space, KNOWN_SEAT_SPACE, KNOWN_SEAT_SPACE_TOL, "section 8.1",
             f"{name}: ball bottom Z {bottom:.3f}, hole floor Z {m['floor']:.3f}, space {space:.3f} mm "
             f"(needs {SEAT_SPACE_MIN:.1f}); the ball goes {m['top'] - bottom:.3f} mm below the top face")
    sag = BALL_R - math.sqrt(BALL_R ** 2 - CONTACT_R ** 2)
    print(f"      calculation: R - sqrt(R^2 - rc^2) = {sag:.3f} mm below the top face; "
          f"a depth of {sag + SEAT_SPACE_MIN:.3f} mm gives {SEAT_SPACE_MIN:.1f} mm. "
          f"For R = 21.40 (42.80 mm ball): {21.40 - math.sqrt(21.40 ** 2 - CONTACT_R ** 2):.3f} mm.")

    print("\n=== 5. Sight line (section 9.1) ===")
    xr = sum(REAR_SIGHT_X) / 2
    xf = sum(FRONT_SIGHT_X) / 2
    z_n = REAR_SIGHT_TOP_Z - NOTCH_DEPTH / 2
    ny0 = boundary(body, (xr, 0, z_n), (xr, -4, z_n))[1]
    ny1 = boundary(body, (xr, 0, z_n), (xr, 4, z_n))[1]
    nz = boundary(body, (xr, 0, 50), (xr, 0, z_n))[2]
    ntop = boundary(body, (xr, 3, 50), (xr, 3, 80))[2]
    c.ok(abs(ny1 - ny0 - NOTCH_W) < 0.005 and abs((ny0 + ny1) / 2) < 0.005 and abs(nz - SIGHT_LINE_Z) < 0.005
         and abs(ntop - nz - NOTCH_DEPTH) < 0.005,
         f"rear notch: Y {ny0:.4f} to {ny1:.4f} (width {ny1 - ny0:.4f}, centre {(ny0 + ny1) / 2:+.4f}), "
         f"bottom Z {nz:.4f}, plate top Z {ntop:.4f} (depth {ntop - nz:.4f})")
    z_b = (FRONT_PLATE_TOP_Z + SIGHT_LINE_Z) / 2
    by0 = boundary(body, (xf, 0, z_b), (xf, -4, z_b))[1]
    by1 = boundary(body, (xf, 0, z_b), (xf, 4, z_b))[1]
    bz = boundary(body, (xf, 0, 50), (xf, 0, 80))[2]
    pz = boundary(body, (xf, 3, 50), (xf, 3, 80))[2]
    c.ok(abs(by1 - by0 - BLADE_W) < 0.005 and abs((by0 + by1) / 2) < 0.005 and abs(bz - SIGHT_LINE_Z) < 0.005
         and abs(pz - FRONT_PLATE_TOP_Z) < 0.005,
         f"front blade: Y {by0:.4f} to {by1:.4f} (width {by1 - by0:.4f}, centre {(by0 + by1) / 2:+.4f}), "
         f"top Z {bz:.4f}; plate top beside the blade Z {pz:.4f}")
    plates = {}
    for nm, xs, zp in (("rear", REAR_SIGHT_X, 40), ("front", FRONT_SIGHT_X, 40)):
        xm = sum(xs) / 2
        x0 = boundary(body, (xm, 3, zp), (xm - 5, 3, zp))[0]
        x1 = boundary(body, (xm, 3, zp), (xm + 5, 3, zp))[0]
        y0 = boundary(body, (xm, 0, zp), (xm, -8, zp))[1]
        y1 = boundary(body, (xm, 0, zp), (xm, 8, zp))[1]
        plates[nm] = (x0, x1)
        c.ok(abs(x0 - xs[0]) < 0.005 and abs(x1 - xs[1]) < 0.005 and abs(y0 - SIGHT_Y[0]) < 0.005
             and abs(y1 - SIGHT_Y[1]) < 0.005,
             f"{nm} plate: X {x0:.4f} to {x1:.4f} (centre {(x0 + x1) / 2:.4f}), Y {y0:.4f} to {y1:.4f}")
    span = (plates["front"][0] + plates["front"][1]) / 2 - (plates["rear"][0] + plates["rear"][1]) / 2
    c.ok(abs(span - SIGHT_LENGTH) < 0.005, f"sight line length (plate centre to plate centre) {span:.4f} mm")

    print("\n=== 6. Parts that can look like a ball (section 7.2) ===")
    for nm, (x0, x1) in plates.items():
        gaps = []
        for b, (bx, _, _) in BALL_CENTRES.items():
            g = max(x0 - (bx + BALL_R), (bx - BALL_R) - x1, 0.0)
            gaps.append((g, b))
        g, b = min(gaps)
        c.ok(g >= SIGHT_BALL_GAP_MIN, f"{nm} sight: nearest ball in X is {b}, gap {g:.3f} mm (>= {SIGHT_BALL_GAP_MIN})")
    print("      circular edges of the solid (diameter, centre, number of edge pieces):")
    bad = []
    for cc, d, k in edges:
        on_axis = [nm for nm, (bx, by, _) in BALL_CENTRES.items() if math.hypot(cc[0] - bx, cc[1] - by) < 0.01]
        where = f"axis of {on_axis[0]}" if on_axis else "not on a seat axis"
        seam = [nm for nm in POSTS if abs(math.hypot(cc[0] - BALL_CENTRES[nm][0], cc[1] - BALL_CENTRES[nm][1])
                                          - (SEAT_OUTER_D / 2 + POST_FILLET_R)) < 0.01
                and abs(cc[2] - (BASE_T + POST_FILLET_R)) < 0.01 and abs(d - 2 * POST_FILLET_R) < 1e-3]
        if seam:
            where += f" (seam edge of the fillet of the post of {seam[0]}: a quarter arc in a vertical plane)"
        note = ""
        if BALL_LIKE_D[0] <= d <= BALL_LIKE_D[1]:
            if on_axis:
                note = "  <- 20 to 80 mm, on a seat axis"
                if on_axis[0] in POSTS and abs(d - (SEAT_OUTER_D + 2 * POST_FILLET_R)) < 1e-3:
                    note += " (tangent edge of the post base fillet, see README)"
            else:
                note = "  <- 20 to 80 mm, NOT ALLOWED"
                bad.append(d)
        print(f"        d {d:8.3f}  centre ({cc[0]:8.3f}, {cc[1]:8.3f}, {cc[2]:7.3f})  x{k}  {where}{note}")
    c.ok(not bad, f"no circular edge of 20 mm to 80 mm diameter outside the seats, pedestals and posts "
                  f"({len(edges)} circular edges in total)")

    print("\n=== 7. V-notches and the near edge (section 4, section 9.2, section 11.1) ===")
    for nm, edge, sgn in (("near", BASE_Y[0], +1), ("far", BASE_Y[1], -1)):
        res = []
        for z in (0.05, BASE_T / 2, BASE_T - 0.05):
            apex = boundary(body, (VNOTCH_X, edge - sgn * 1, z), (VNOTCH_X, edge + sgn * 4, z))[1]
            yh = edge + sgn * VNOTCH_DEPTH / 2
            w0 = boundary(body, (VNOTCH_X, yh, z), (VNOTCH_X - 3, yh, z))[0]
            w1 = boundary(body, (VNOTCH_X, yh, z), (VNOTCH_X + 3, yh, z))[0]
            depth = abs(apex - edge)
            ang = 2 * math.degrees(math.atan(((w1 - w0) / 2) / (VNOTCH_DEPTH / 2)))
            res.append((z, depth, ang, (w0 + w1) / 2))
        good = all(abs(d - VNOTCH_DEPTH) < 0.005 and abs(a - VNOTCH_ANGLE) < 0.05 and abs(xc - VNOTCH_X) < 0.005
                   for _, d, a, xc in res)
        c.ok(good, f"{nm} edge V-notch: " + "; ".join(f"Z {z:.2f}: depth {d:.4f}, angle {a:.3f} deg, centre X {xc:+.4f}"
                                                     for z, d, a, xc in res))
    # near edge: straight at Y = -30 outside the notch and outside the corner radii
    xs = np.linspace(BASE_X[0] + BASE_CORNER_R, BASE_X[1] - BASE_CORNER_R, 401)
    xs = xs[np.abs(xs - VNOTCH_X) > VNOTCH_DEPTH + 0.05]
    dev = max(abs(boundary(body, (x, BASE_Y[0] + 1, BASE_T / 2), (x, BASE_Y[0] - 1, BASE_T / 2))[1] - BASE_Y[0])
              for x in xs[::4])
    c.ok(dev < 1e-4, f"near edge at Y = {BASE_Y[0]}: largest deviation {dev:.2e} mm over X "
                     f"{xs[0]:.1f} to {xs[-1]:.1f} (outside the V-notch)")
    straight = (BASE_X[1] - BASE_X[0]) - 2 * BASE_CORNER_R
    c.ok_or_known(straight >= 210 - 1e-9, straight, KNOWN_STRAIGHT, KNOWN_STRAIGHT_TOL, "section 9.2 against 11.1",
         f"straight length of the near edge: {straight:.1f} mm between the corner radii "
         f"(section 9.2 asks for a straight edge of 210 mm; corner radius {BASE_CORNER_R} of section 11.1; "
         f"the V-notch of section 4 cuts it at X = 0, {2 * VNOTCH_DEPTH:.1f} mm wide)")

    print("\n=== 8. Spirit level pocket (section 10) ===")
    px, py = SPIRIT_LEVEL_XY
    zp = BASE_T - 1
    x0 = boundary(body, (px, py, zp), (px - 10, py, zp))[0]
    x1 = boundary(body, (px, py, zp), (px + 10, py, zp))[0]
    y0 = boundary(body, (px, py, zp), (px, py - 10, zp))[1]
    y1 = boundary(body, (px, py, zp), (px, py + 10, zp))[1]
    fl = boundary(body, (px, py, -1 + 1.01), (px, py, BASE_T - 0.5))[2]
    d_meas = x1 - x0
    vial_top = fl + SPIRIT_LEVEL_VIAL_H
    c.ok(abs((x0 + x1) / 2 - px) < 0.005 and abs((y0 + y1) / 2 - py) < 0.005,
         f"pocket centre ({(x0 + x1) / 2:.4f}, {(y0 + y1) / 2:.4f}), design ({px}, {py})")
    c.ok(d_meas <= SPIRIT_LEVEL_POCKET_D_MAX, f"pocket diameter {d_meas:.4f} (Y: {y1 - y0:.4f}) <= {SPIRIT_LEVEL_POCKET_D_MAX}")
    c.ok(fl >= POCKET_FLOOR_MIN, f"pocket floor Z {fl:.4f}: floor thickness {fl:.4f} >= {POCKET_FLOOR_MIN}")
    c.ok(vial_top <= SPIRIT_LEVEL_TOP_Z_MAX,
         f"top of a vial of {SPIRIT_LEVEL_VIAL_H} mm on the floor: Z {vial_top:.3f} <= {SPIRIT_LEVEL_TOP_Z_MAX}")
    near = {f"support of {k}": f["pocket"].distance(s) for k, s in f["supports"].items()}
    near.update({f"mark {k}": f["pocket"].distance(t) for k, t in f["marks"].items()})
    near["near edge (Y = -30)"] = (py - SPIRIT_LEVEL_POCKET_D / 2) - BASE_Y[0]
    k_min = min(near, key=near.get)
    c.ok(near[k_min] >= MARK_CLEARANCE_MIN, f"pocket: nearest feature {k_min} at {near[k_min]:.2f} mm")

    print("\n=== 9. Engraved marks (section 7.2, section 11.1) ===")
    if f["mark_error"]:
        c.ok(False, f"marks: {f['mark_error']}")
    removed = f["body_no_marks"].Volume() - body.Volume()
    c.ok(removed > 0, f"volume removed by the marks: {removed:.2f} mm^3")
    features = {"rear sight": f["rear_sight"], "front sight": f["front_sight"], "pocket": f["pocket"]}
    features.update({f"support of {k}": s for k, s in f["supports"].items()})
    features.update({f"seat of {k}": s for k, s in f["seats"].items()})
    features.update({f"V-notch {i + 1}": s for i, s in enumerate(f["vnotches"])})
    for k, t in f["marks"].items():
        cut = f["body_no_marks"].intersect(t)
        cbb = tight_bbox(cut)
        dist = {fk: t.distance(fs) for fk, fs in features.items()}
        fk = min(dist, key=dist.get)
        tbb = tight_bbox(t)
        edge_gap = min(tbb.xmin - BASE_X[0], BASE_X[1] - tbb.xmax, tbb.ymin - BASE_Y[0], BASE_Y[1] - tbb.ymax)
        c.ok(abs(cbb.zmin - (BASE_T - MARK_DEPTH)) < 1e-4 and abs(cbb.zmax - BASE_T) < 1e-4 and cut.Volume() > 0
             and dist[fk] >= MARK_CLEARANCE_MIN and edge_gap >= MARK_CLEARANCE_MIN,
             f"{k}: cut Z {cbb.zmin:.3f} to {cbb.zmax:.3f} (depth {cbb.zmax - cbb.zmin:.3f}), volume {cut.Volume():.2f}, "
             f"X {tbb.xmin:.1f} to {tbb.xmax:.1f}, Y {tbb.ymin:.1f} to {tbb.ymax:.1f}, "
             f"nearest feature {fk} at {dist[fk]:.2f} mm, base edge at {edge_gap:.2f} mm")

    # material between two adjacent letters of each text mark
    for k, t in f["marks"].items():
        if not (k.startswith("label_") or k.startswith("text_")):
            continue
        gaps = letter_gaps(t)
        g = min(gaps)
        c.ok(g >= MARK_LETTER_GAP_MIN,
             f"{k}: smallest gap between adjacent letters {g:.3f} mm (>= {MARK_LETTER_GAP_MIN}); "
             f"{len(gaps) + 1} letters, gaps " + ", ".join(f"{v:.2f}" for v in gaps)
             + f"; extra space after each letter {TEXT_TRACKING.get(_MARK_TEXT[k], 0.0):.2f} mm")

    # the marks must be visible from above with the balls installed
    for k, t in f["marks"].items():
        pts = [v.toTuple() for v in t.Vertices()]
        gap = min(math.hypot(px - bx, py - by) - BALL_R for px, py, _ in pts for bx, by, _ in BALL_CENTRES.values())
        c.ok(gap > 0, f"{k}: outside the shadow of the balls seen from above (nearest vertex {gap:.2f} mm "
                      f"outside a ball outline)")

    print("\n=== 10. Fixture definition tool ===")
    tool = OUT_DIR / "make_fixture_definition.py"
    cp = subprocess.run([sys.executable, str(tool), "--self-test"], capture_output=True, text=True)
    for line in cp.stdout.splitlines():
        print("      " + line)
    c.ok(cp.returncode == 0, f"make_fixture_definition.py --self-test: exit status {cp.returncode}")
    d = json.loads((OUT_DIR / "fixture-definition-design.json").read_text(encoding="utf-8"))
    pos_ok = all(abs(d["design_positions_m"][k][i] - BALL_CENTRES[k][i] / 1000) < 1e-12
                 for k in BALL_CENTRES for i in range(3))
    c.ok(pos_ok and d["measured_positions_m"] is None and d["measurement"] is None and d["spirit_level"] is True,
         f"fixture-definition-design.json: fixture_id {d['fixture_id']!r}, design positions = model, "
         f"measured_positions_m null, measurement null, spirit_level true")

    print("\n=== 11. Print size ===")
    bb = tight_bbox(body)
    for nm, (bx, by) in BEDS.items():
        mx, my = (bx - bb.xlen) / 2, (by - bb.ylen) / 2
        c.ok(mx >= 0 and my >= 0, f"bed {nm}: part {bb.xlen:.1f} x {bb.ylen:.1f} x {bb.zlen:.1f}, "
                                  f"space at each side {mx:.1f} mm (X) and {my:.1f} mm (Y)")

    print()
    if c.fails:
        print(f"{len(c.fails)} CHECK(S) FAILED:")
        for msg in c.fails:
            print("  - " + msg)
    print(f"{'ALL CHECKS PASSED' if not c.fails else 'NOT ALL CHECKS PASSED'}; {len(c.known)} KNOWN item(s): "
          "lines from the known conflicts of the specification (README, 'Conflicts with the specification', "
          "items 1 and 2). KNOWN lines do not make the exit status non-zero.")
    return c.fails


# --------------------------------------------------------------------------
# Output
# --------------------------------------------------------------------------
def export_all(f):
    body = f["body"]
    cq.exporters.export(cq.Workplane().add(body), str(OUT_DIR / "calibration-fixture.stl"),
                        tolerance=STL_TOL, angularTolerance=STL_ANG_TOL)
    cq.exporters.export(cq.Workplane().add(body), str(OUT_DIR / "calibration-fixture.step"))
    asm = cq.Assembly(name="calibration-fixture")
    asm.add(body, name="fixture", color=cq.Color(*BODY_COLOUR))
    for n, b in f["balls"].items():
        asm.add(b, name=f"ball_{n}", color=cq.Color(*BALL_COLOUR))
    asm.save(str(OUT_DIR / "calibration-fixture-assembly.step"))
    sys.path.insert(0, str(OUT_DIR))
    from make_fixture_definition import design_definition, DESIGN_POSITIONS_M
    for k, v in BALL_CENTRES.items():          # the two scripts must agree
        assert all(abs(DESIGN_POSITIONS_M[k][i] - v[i] / 1000) < 1e-12 for i in range(3)), k
    (OUT_DIR / "fixture-definition-design.json").write_text(json.dumps(design_definition(), indent=2) + "\n",
                                                            encoding="utf-8")
    print("wrote calibration-fixture.stl, calibration-fixture.step, calibration-fixture-assembly.step, "
          "fixture-definition-design.json")


def render(f):
    import vtk

    def poly(shape, tol=0.03):
        verts, tris = shape.tessellate(tol, 0.1)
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

    items = [(f["body"], BODY_COLOUR, True)] + [(b, BALL_COLOUR, False) for b in f["balls"].values()]
    actors = []
    for shape, col, edges in items:
        pd = poly(shape)
        m = vtk.vtkPolyDataMapper()
        m.SetInputData(pd)
        a = vtk.vtkActor()
        a.SetMapper(m)
        p = a.GetProperty()
        p.SetColor(*col)
        p.SetAmbient(0.25)
        p.SetDiffuse(0.8)
        p.SetSpecular(0.25 if edges else 0.1)
        p.SetSpecularPower(20)
        actors.append(a)
        if edges:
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
            ea.GetProperty().SetColor(*EDGE_COLOUR)
            ea.GetProperty().SetLineWidth(1.5)
            actors.append(ea)

    centre = np.array([65.0, 40.0, 50.0])
    # name: (camera direction from the centre, view up, parallel, zoom, focal point, distance, view angle)
    views = {
        "calibration-fixture-iso.png": ((-0.45, -1.0, 0.75), (0, 0, 1), False, 1.05, centre, None, None),
        "calibration-fixture-top.png": ((0, 0, 1), (0, 1, 0), True, 1.15, centre, None, None),
        "calibration-fixture-unit-view.png": ((0, -1, 0), (0, 0, 1), True, 1.15, centre, None, None),
        # Eye 350 mm behind the rear sight (section 9.1, step 2), in the plane Y = 0.
        # An eye at Z = 62.0 exactly sees the blade top on the notch bottom and
        # no part of the blade. Thus the eye is SIGHT_EYE_DZ higher: the blade
        # top then shows at the middle of the notch.
        "calibration-fixture-sight-view.png": ((-552.0, 0, SIGHT_EYE_DZ), (0, 0, 1), False, 1.0,
                                               np.array([166.0, 0.0, SIGHT_LINE_Z]), None, 3.0),
    }
    for name, (d, up, para, zoom, fp, dist, vangle) in views.items():
        r = vtk.vtkRenderer()
        r.SetBackground(0.96, 0.96, 0.96)
        for a in actors:
            r.AddActor(a)
        kit = vtk.vtkLightKit()
        kit.SetKeyLightIntensity(0.9)
        kit.AddLightsToRenderer(r)
        w = vtk.vtkRenderWindow()
        w.SetOffScreenRendering(1)
        w.SetMultiSamples(8)
        w.AddRenderer(r)
        w.SetSize(RENDER_W, RENDER_H)
        cam = r.GetActiveCamera()
        dn = np.array(d, float) / np.linalg.norm(d)
        cam.SetFocalPoint(*fp)
        cam.SetPosition(*(fp + (dist or 1000) * dn) if dist or not vangle else fp + np.array(d, float))
        cam.SetViewUp(*up)
        if para:
            cam.ParallelProjectionOn()
        if vangle:
            cam.SetViewAngle(vangle)
        else:
            r.ResetCamera()
            cam.Zoom(zoom)
        r.ResetCameraClippingRange()
        if vangle:
            cam.SetClippingRange(10, 2000)
        w.Render()
        flt = vtk.vtkWindowToImageFilter()
        flt.SetInput(w)
        flt.Update()
        wr = vtk.vtkPNGWriter()
        wr.SetFileName(str(OUT_DIR / name))
        wr.SetInputConnection(flt.GetOutputPort())
        wr.Write()
        print(f"wrote {name}")


def main() -> int:
    f = build()
    if f["mark_error"]:
        print(f"NOTE: {f['mark_error']}")
    export_all(f)
    if "--render" in sys.argv:
        render(f)
    fails = check(f)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
