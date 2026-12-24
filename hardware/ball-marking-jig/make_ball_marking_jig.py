#!/usr/bin/env python3
"""Make the print files for the FlopShot ball marking jig.

The jig is a printed shell that goes around a golf ball. It has radial holes
for a paint marker. The user puts a known dot pattern on the ball through the
holes. The pattern comes from dot-pattern-a1.json (first candidate A1 for
issue #102).

Parts: half A, half B and two clips. The two halves meet at the split plane.
The clips go on the stacked ears and hold the halves together. The clip is
revision 2: a spring clip with a pull tab. It fits the halves of revision 1.

Run:  python3 make_ball_marking_jig.py            (build, export, check)
      python3 make_ball_marking_jig.py --render   (also write PNG pictures)
Needs: cadquery, trimesh, numpy, rtree, shapely, networkx. VTK (comes with
cadquery) and matplotlib for --render.

All dimensions are in millimetres. Angles are in degrees.
Ball frame: the origin is the ball centre. +Z is the pole of half A.
The split plane is Z = 0. Latitude is the angle from the split plane.
Longitude is the angle about +Z from +X.
Print frame of half A: the same as the ball frame.
Print frame of half B: the ball frame turned 180 degrees about the X axis.
Then the split face of each half is on the bed (Z = 0) and the dome is up.
Print frame of the clip: X = radial, from the edge of the flange to the outside.
Y = across the two stacked ears. Z = tangential (the clip is on its side).
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np
import cadquery as cq

# --------------------------------------------------------------------------
# PARAMETERS
# --------------------------------------------------------------------------
# Ball and marker
BALL_D = 42.67                     # smallest permitted golf ball
NIB_MM = 2.0                       # width of the chisel nib. ASSUMPTION: not measured.
PATTERN_FILE = "dot-pattern-a1.json"

# Shell
STANDOFF = 0.5                     # inside of the shell is BALL_D/2 + STANDOFF
WALL = 1.8                         # shell thickness
PAD_CLEARANCE = 0.10               # contact surfaces are at BALL_D/2 + PAD_CLEARANCE
LIP_LAT = 5.0                      # seat lip from the split plane to this latitude
POLE_WINDOW_LAT = 70.0             # open above this latitude (cone, apex at the ball centre)

# Pads (4 on each half). The script selects the longitudes.
PAD_COUNT = 4
PAD_LAT = 40.0                     # latitude of the pad centres (half B: -PAD_LAT)
PAD_R = 4.0                        # angular radius of a pad
PAD_R_MIN = 2.0                    # the script does not make a pad smaller than this
PAD_R_STEP = 0.5                   # step to make the pad smaller if necessary
PAD_HOLE_MIN = 6.0                 # pad edge to hole edge, minimum angle
PAD_GAP_MAX = 150.0                # largest longitude gap between adjacent pads
PAD_LON_STEP = 0.5                 # search step for the pad longitudes
PAD_OVERLAP = 0.05                 # pads and lip go this far into the shell (one body)

# Flange and ears
FLANGE_W = 3.0                     # ring outside the shell, at the split plane
FLANGE_T = 2.0
EAR_LONS = (0.0, 150.0)            # the same ball-frame longitudes on A and B
EAR_W = 10.0                       # tangential width
EAR_REACH = 8.0                    # beyond the flange
EAR_T = 2.0
EAR_ROOT_IN = 1.0                  # the ear starts this far inside the flange edge
MARK_HOLE_D = 2.5                  # through hole in the ear at lon 0 of half A only
MARK_EAR_LON = 0.0

# Dot holes (radial cones)
HOLE_HALF_ANGLE = 20.0             # wider to the outside
HOLE_OUT_EXTRA = 1.0               # the cutting cone goes this far past the outer surface

# Clip, revision 2 (a spring clip: two arms, a tongue with two guides, a pull tab).
# X values are distances from the edge of the flange, to the outside.
CLIP_W = 15.0                      # tangential width (the height of the print)
CLIP_ARM_T = 1.4                   # thickness of each spring arm
CLIP_GAP_EXTRA = 0.6               # gap between the arms minus two ear thicknesses
CLIP_GRIP = 0.4                    # two ear thicknesses minus the gap at the two ridges
CLIP_MOUTH = 0.8                   # the arm tips are this far from the flange
CLIP_RIDGE_X = (1.7, 2.3)          # flat top of the ridge on each arm
CLIP_RIDGE_END_X = 3.2             # the ridge is back at the arm face here
CLIP_LEAD_IN = 0.2                 # the mouth is this much wider than the gap, on each side
CLIP_TONGUE_X = EAR_REACH          # front face of the tongue: the tips of the ears stop on it
CLIP_TONGUE_T = 3.0                # thickness of the tongue and of the guides
CLIP_GUIDE_FIT = 0.4               # space between an ear and each guide, at the tongue
CLIP_GUIDE_ANGLE = 45.0            # each guide face opens to the mouth by this angle (the overhang of the top guide)
CLIP_ARM_ROOT_X = 11.5             # the arms start at the spine here
CLIP_SLOT_R = 0.3                  # fillet at the closed end of each slot (arm root)
CLIP_SPINE_X = 13.5                # rear face of the spine
CLIP_NECK_X = 15.5                 # the neck of the pull tab goes to here
CLIP_NECK_T = 4.0                  # thickness of the neck
CLIP_HEAD_X = 18.0                 # rear face of the head of the pull tab
CLIP_SLOT_MIN = 0.6                # smallest permitted slot between an arm and the tongue
CLIP_GAP = 2 * EAR_T + CLIP_GAP_EXTRA          # 4.6
CLIP_JAW = 2 * EAR_T - CLIP_GRIP               # 3.6
CLIP_OUT_T = CLIP_GAP + 2 * CLIP_ARM_T         # 7.4
CLIP_GUIDE_LEN = ((CLIP_W - EAR_W) / 2 - CLIP_GUIDE_FIT) / math.tan(math.radians(CLIP_GUIDE_ANGLE))
CLIP_GUIDE_START_X = CLIP_TONGUE_X - CLIP_GUIDE_LEN    # 5.9: the two guides start here

# Rules
FEATURE_GAP_MIN = 1.2              # hole edge to lip, window, pad or other hole, along the surface
OVERHANG_MAX = 70.0                # from the vertical, print orientation
BALL_FIT_TOL = 0.01

# Checks
RAY_AZIMUTHS = 12                  # rays on a cone around each dot axis
HOLE_D_TOL = 0.10
RANDOM_RAYS = 2000
RANDOM_SEED = 102
RANDOM_MARGIN = 1.0                # random rays: margin to holes, windows, split plane
SURFACE_SAMPLES = 400000
EAR_STACK_TOL = 0.05

# Export and pictures
STL_TOL = 0.004                    # must be less than BALL_FIT_TOL (chord sag of the contact faces)
STL_ANG_TOL = 0.05
RENDER_W = 900
RENDER_H = 700
A_COLOUR = (0.18, 0.30, 0.45)
B_COLOUR = (0.45, 0.30, 0.18)
CLIP_COLOUR = (0.25, 0.25, 0.27)
BALL_COLOUR = (0.97, 0.97, 0.95)
EDGE_COLOUR = (0.70, 0.70, 0.72)

OUT_DIR = Path(__file__).resolve().parent

# Derived values
R_BALL = BALL_D / 2                            # 21.335
R_CONTACT = R_BALL + PAD_CLEARANCE             # 21.435
R_IN = R_BALL + STANDOFF                       # 21.835
R_OUT = R_IN + WALL                            # 23.635
R_FLANGE = R_OUT + FLANGE_W                    # 26.635
R_EAR_TIP = R_FLANGE + EAR_REACH               # 34.635


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------
def unit(lat: float, lon: float) -> np.ndarray:
    la, lo = math.radians(lat), math.radians(lon)
    return np.array([math.cos(la) * math.cos(lo), math.cos(la) * math.sin(lo), math.sin(la)])


def ang(u, v) -> float:
    """Angle between two unit vectors (degrees)."""
    return math.degrees(math.acos(max(-1.0, min(1.0, float(np.dot(u, v))))))


def load_pattern():
    d = json.loads((OUT_DIR / PATTERN_FILE).read_text(encoding="utf-8"))
    sizes = d["dot_diameter_mm"]
    dots = []
    for e in d["dots"]:
        u = unit(e["lat_deg"], e["lon_deg"])
        if np.linalg.norm(u - np.array(e["unit"])) > 1e-5:
            sys.exit(f"STOP: dot {e['id']}: the unit vector in {PATTERN_FILE} does not agree with lat and lon")
        if (e["half"] == "A") != (e["lat_deg"] > 0):
            sys.exit(f"STOP: dot {e['id']}: the half does not agree with the latitude")
        dots.append(dict(id=e["id"], half=e["half"], lat=e["lat_deg"], lon=e["lon_deg"],
                         size=e["size"], d=float(sizes[e["size"]]), u=u))
    return d, dots


def hole_apex(d: float) -> float:
    """Distance from the ball centre to the apex of the hole cone, on the axis.
    The cone cuts the inside surface (radius R_IN) on a circle of diameter d."""
    b = math.asin(d / 2 / R_IN)
    return R_IN * math.cos(b) - (d / 2) / math.tan(math.radians(HOLE_HALF_ANGLE))


def hole_ang_r(d: float, r: float) -> float:
    """Angular radius (from the ball centre) of the hole edge on the sphere of radius r."""
    a0, t = hole_apex(d), math.tan(math.radians(HOLE_HALF_ANGLE))
    lo, hi = 0.0, math.pi / 2
    for _ in range(80):            # r sin(b) = (r cos(b) - a0) tan(h)
        m = (lo + hi) / 2
        if r * math.sin(m) < (r * math.cos(m) - a0) * t:
            lo = m
        else:
            hi = m
    return math.degrees(lo)


def select_pads(dots, half: str):
    """Pad longitudes: as far as possible from every hole edge, no gap above PAD_GAP_MAX."""
    lat = PAD_LAT if half == "A" else -PAD_LAT
    own = [x for x in dots if x["half"] == half]
    lons = np.arange(0.0, 360.0, PAD_LON_STEP)

    def clearance(lon, pr):
        p = unit(lat, lon)
        return min(ang(p, x["u"]) - hole_ang_r(x["d"], R_IN) - pr for x in own)

    def cover(cand, gmax):
        """Greedy: PAD_COUNT points from cand with all circular gaps <= gmax."""
        cand = sorted(cand)
        best = None
        for s in cand:
            sel, cur = [s], s
            for _ in range(PAD_COUNT - 1):
                nxt = [c for c in cand if 0 < (c - cur) % 360 <= gmax]
                if not nxt:
                    break
                cur = max(nxt, key=lambda c: (c - cur) % 360)
                sel.append(cur)
            if len(set(sel)) == PAD_COUNT and (s - sel[-1]) % 360 <= gmax:
                gaps = [(sel[(i + 1) % PAD_COUNT] - sel[i]) % 360 for i in range(PAD_COUNT)]
                if best is None or max(gaps) < best[1]:
                    best = (sel, max(gaps))
        return best

    pr = PAD_R
    while pr >= PAD_R_MIN - 1e-9:
        c = {lon: clearance(lon, pr) for lon in lons}
        # Largest threshold that still gives a cover with gaps <= PAD_GAP_MAX.
        for t in sorted(set(round(v, 2) for v in c.values() if v >= PAD_HOLE_MIN), reverse=True):
            res = cover([lon for lon in lons if c[lon] >= t - 1e-9], PAD_GAP_MAX)
            if res:
                sel = sorted(res[0])
                return dict(lat=lat, lons=sel, r=pr, min_clear=min(c[x] for x in sel),
                            clear=[c[x] for x in sel], max_gap=res[1], reduced=pr < PAD_R)
        pr -= PAD_R_STEP
    sys.exit(f"STOP: half {half}: no pad positions with {PAD_HOLE_MIN} degrees to the holes, "
             f"even with pad radius {PAD_R_MIN}")


def feature_gaps(dots, pads):
    """Smallest distances along the surface (mm) between the features. Returns a list of rows."""
    rows = []
    lat_fl = math.degrees(math.asin(FLANGE_T / R_OUT))
    for x in dots:
        bi, bo = hole_ang_r(x["d"], R_IN), hole_ang_r(x["d"], R_OUT)
        alat = abs(x["lat"])
        rows.append(("lip", x["id"], (alat - bi - LIP_LAT) * math.radians(1) * R_IN))
        rows.append(("flange", x["id"], (alat - bo - lat_fl) * math.radians(1) * R_OUT))
        rows.append(("window", x["id"], min((POLE_WINDOW_LAT - alat - bi) * R_IN,
                                            (POLE_WINDOW_LAT - alat - bo) * R_OUT) * math.radians(1)))
        p = pads[x["half"]]
        for lon in p["lons"]:
            g = ang(unit(p["lat"], lon), x["u"]) - bi - p["r"]
            rows.append((f"pad {lon:.1f}", x["id"], g * math.radians(1) * R_IN))
        for y in dots:
            if y["id"] <= x["id"] or y["half"] != x["half"]:
                continue
            a = ang(x["u"], y["u"])
            gi = (a - bi - hole_ang_r(y["d"], R_IN)) * R_IN
            go = (a - bo - hole_ang_r(y["d"], R_OUT)) * R_OUT
            rows.append((f"hole {y['id']}", x["id"], min(gi, go) * math.radians(1)))
    return rows


# --------------------------------------------------------------------------
# Build
# --------------------------------------------------------------------------
def pt(r, lat):
    return (r * math.cos(math.radians(lat)), r * math.sin(math.radians(lat)))


def make_body_a() -> cq.Shape:
    """Shell, seat lip, flange and pole window of half A: one revolved profile.
    Profile in the plane (radius, Z)."""
    lat_fl = math.degrees(math.asin(FLANGE_T / R_OUT))
    wp = (cq.Workplane("XZ")
          .moveTo(R_CONTACT, 0)
          .lineTo(R_FLANGE, 0)
          .lineTo(R_FLANGE, FLANGE_T)
          .lineTo(*pt(R_OUT, lat_fl))
          .threePointArc(pt(R_OUT, (lat_fl + POLE_WINDOW_LAT) / 2), pt(R_OUT, POLE_WINDOW_LAT))
          .lineTo(*pt(R_IN, POLE_WINDOW_LAT))
          .threePointArc(pt(R_IN, (POLE_WINDOW_LAT + LIP_LAT) / 2), pt(R_IN, LIP_LAT))
          .lineTo(*pt(R_CONTACT, LIP_LAT))
          .threePointArc(pt(R_CONTACT, LIP_LAT / 2), (R_CONTACT, 0))
          .close()
          .revolve(360, (0, 0, 0), (0, 1, 0)))
    return wp.val()


def make_pad(lat: float, lon: float, pr: float) -> cq.Shape:
    """Spherical shell from R_CONTACT to R_IN + PAD_OVERLAP, inside a cone with its apex at the
    ball centre. The poles of the spheres are on the Z axis, away from the pad (no degenerate
    triangles in the STL file)."""
    ro = R_IN + PAD_OVERLAP
    band = cq.Solid.makeSphere(ro, angleDegrees1=-90, angleDegrees2=90).cut(
        cq.Solid.makeSphere(R_CONTACT, angleDegrees1=-90, angleDegrees2=90))
    h = ro + 1.0
    cone = cq.Solid.makeCone(0, h * math.tan(math.radians(pr)), h, cq.Vector(0, 0, 0),
                             cq.Vector(*unit(lat, lon)))
    return band.intersect(cone)


def make_hole_tool(x) -> cq.Shape:
    a0 = hole_apex(x["d"])
    h = R_OUT + HOLE_OUT_EXTRA - a0
    r2 = h * math.tan(math.radians(HOLE_HALF_ANGLE))
    return cq.Solid.makeCone(0, r2, h, cq.Vector(*(a0 * x["u"])), cq.Vector(*x["u"]))


def make_ear(lon: float, z0: float, z1: float) -> cq.Shape:
    r0 = R_FLANGE - EAR_ROOT_IN
    b = cq.Solid.makeBox(R_EAR_TIP - r0, EAR_W, z1 - z0, cq.Vector(r0, -EAR_W / 2, z0))
    return b.rotate(cq.Vector(0, 0, 0), cq.Vector(0, 0, 1), lon)


def make_half(half: str, dots, pads) -> cq.Shape:
    """One half in the ball frame."""
    body = make_body_a()
    zs = (0.0, EAR_T)
    if half == "B":
        body = body.mirror("XY")
        zs = (-EAR_T, 0.0)
    p = pads[half]
    for lon in p["lons"]:
        body = body.fuse(make_pad(p["lat"], lon, p["r"]))
    for lon in EAR_LONS:
        body = body.fuse(make_ear(lon, *zs))
    body = body.clean()
    tools = [make_hole_tool(x) for x in dots if x["half"] == half]
    if half == "A":
        rm = R_FLANGE + EAR_REACH / 2
        c = cq.Solid.makeCylinder(MARK_HOLE_D / 2, EAR_T + 2, cq.Vector(rm, 0, -1), cq.Vector(0, 0, 1))
        tools.append(c.rotate(cq.Vector(0, 0, 0), cq.Vector(0, 0, 1), MARK_EAR_LON))
    tool = tools[0]
    for t in tools[1:]:
        tool = tool.fuse(t)
    return body.cut(tool).clean()


def to_print(shape: cq.Shape, half: str) -> cq.Shape:
    if half == "A":
        return shape
    return shape.rotate(cq.Vector(0, 0, 0), cq.Vector(1, 0, 0), 180)


def clip_guide_half_width(x: float) -> float:
    """Half of the free tangential width between the two guides at X = x.
    It is EAR_W / 2 + CLIP_GUIDE_FIT at the tongue and it becomes larger to the mouth."""
    return (EAR_W / 2 + CLIP_GUIDE_FIT
            + (CLIP_TONGUE_X - x) * math.tan(math.radians(CLIP_GUIDE_ANGLE)))


def make_clip(ridges: bool = True) -> cq.Shape:
    """Revision 2. Print orientation: on its side, the profile on the bed.
    X = radial from the edge of the flange, Y = across the two stacked ears, Z = tangential.

    - Two spring arms hold the stacked ears. A ridge near the tip of each arm makes the gap
      smaller than the stack, thus the arms bend and clamp. The layers follow the arms.
    - A tongue between the arms has two guides, one on each side of the ears. The tips of
      the ears stop on the tongue. At the tongue, each guide is CLIP_GUIDE_FIT from the ear.
      The guide faces open to the mouth, thus the top guide prints without support. The
      guides keep the ears of the two halves on each other. The tongue is not attached to
      the arms, thus it does not make them stiff.
    - A pull tab (neck and head) is behind the spine.
    ridges=False gives the clip without the two ridges (for the overlap check)."""
    g, jaw, out = CLIP_GAP / 2, CLIP_JAW / 2, CLIP_OUT_T / 2
    tt, nk = CLIP_TONGUE_T / 2, CLIP_NECK_T / 2
    if g - tt < CLIP_SLOT_MIN:
        sys.exit(f"STOP: the slot between an arm and the tongue is {g - tt:.2f} mm, "
                 f"less than {CLIP_SLOT_MIN} mm.")
    inner = [(CLIP_ARM_ROOT_X, g)]
    if ridges:
        inner += [(CLIP_RIDGE_END_X, g), (CLIP_RIDGE_X[1], jaw), (CLIP_RIDGE_X[0], jaw)]
    inner += [(CLIP_MOUTH, g + CLIP_LEAD_IN)]
    upper = ([(CLIP_TONGUE_X, tt), (CLIP_ARM_ROOT_X, tt)] + inner +
             [(CLIP_MOUTH, out), (CLIP_SPINE_X, out), (CLIP_SPINE_X, nk), (CLIP_NECK_X, nk),
              (CLIP_NECK_X, out), (CLIP_HEAD_X, out)])
    pts = upper + [(x, -y) for x, y in reversed(upper)]
    c = cq.Workplane("XY").polyline(pts).close().extrude(CLIP_W)
    # Round the closed end of each slot: less stress at the root of each arm.
    for s in (1, -1):
        ym = s * (g + tt) / 2
        sel = cq.selectors.BoxSelector((CLIP_ARM_ROOT_X - 0.05, ym - (g - tt), -0.1),
                                       (CLIP_ARM_ROOT_X + 0.05, ym + (g - tt), CLIP_W + 0.1))
        c = c.edges(sel).edges("|Z").fillet(min(CLIP_SLOT_R, (g - tt) / 2 - 0.05))
    body = c.val()
    # Two guides on the front face of the tongue. Bottom guide: on the bed. Top guide: an
    # overhang of 45 degrees from the tongue.
    x0, x1 = CLIP_GUIDE_START_X, CLIP_TONGUE_X
    for top in (False, True):
        z0 = CLIP_W if top else 0.0
        sgn = -1 if top else 1
        h0 = CLIP_W / 2 - clip_guide_half_width(x0)
        h1 = CLIP_W / 2 - clip_guide_half_width(x1)
        tri = [(x0, z0 + sgn * h0), (x1, z0 + sgn * h1), (x1, z0)]
        if h0 > 1e-9:
            tri.append((x0, z0))
        r = (cq.Workplane("XZ").polyline(tri).close().extrude(CLIP_TONGUE_T / 2, both=True))
        body = body.fuse(r.val())
    return body.clean()


def clip_matrix(lon: float) -> np.ndarray:
    """Clip print frame -> ball frame (4 x 4). Print X = 0 is at R_FLANGE, the middle of the
    gap between the arms is at Z = 0, the clip is on the ear at longitude lon."""
    m = np.array([[1, 0, 0, R_FLANGE],
                  [0, 0, 1, -CLIP_W / 2],
                  [0, -1, 0, 0],
                  [0, 0, 0, 1]], float)
    c, s = math.cos(math.radians(lon)), math.sin(math.radians(lon))
    rz = np.array([[c, -s, 0, 0], [s, c, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]])
    return rz @ m


def place_clip(clip: cq.Shape, lon: float) -> cq.Shape:
    from OCP.gp import gp_Trsf
    m = clip_matrix(lon)
    t = gp_Trsf()
    t.SetValues(*[float(v) for v in m[:3].ravel()])
    return cq.Shape.cast(clip.wrapped.Moved(cq.occ_impl.geom.TopLoc_Location(t)))


def build():
    meta, dots = load_pattern()
    pads = {h: select_pads(dots, h) for h in ("A", "B")}
    gaps = feature_gaps(dots, pads)
    worst = min(gaps, key=lambda g: g[2])
    if worst[2] < FEATURE_GAP_MIN:
        sys.exit(f"STOP: dot {worst[1]} to {worst[0]}: {worst[2]:.2f} mm along the surface, "
                 f"less than {FEATURE_GAP_MIN} mm. Change the parameters or the pattern.")
    f = dict(meta=meta, dots=dots, pads=pads, gaps=gaps)
    f["ball_frame"] = {h: make_half(h, dots, pads) for h in ("A", "B")}
    f["print"] = {h: to_print(f["ball_frame"][h], h) for h in ("A", "B")}
    f["clip"] = make_clip()
    f["clips_ball_frame"] = [place_clip(f["clip"], lon) for lon in EAR_LONS]
    f["clips_no_ridge_ball_frame"] = [place_clip(make_clip(ridges=False), lon) for lon in EAR_LONS]
    f["ball"] = cq.Solid.makeSphere(R_BALL, angleDegrees1=-90, angleDegrees2=90)
    return f


# --------------------------------------------------------------------------
# Export
# --------------------------------------------------------------------------
FILES = {"A": "ball-marking-jig-half-a.stl", "B": "ball-marking-jig-half-b.stl",
         "clip": "ball-marking-jig-clip-r2.stl", "asm": "ball-marking-jig-assembly.step"}


def export_all(f):
    for h in ("A", "B"):
        cq.exporters.export(cq.Workplane().add(f["print"][h]), str(OUT_DIR / FILES[h]),
                            tolerance=STL_TOL, angularTolerance=STL_ANG_TOL)
    cq.exporters.export(cq.Workplane().add(f["clip"]), str(OUT_DIR / FILES["clip"]),
                        tolerance=STL_TOL, angularTolerance=STL_ANG_TOL)
    asm = cq.Assembly(name="ball-marking-jig")
    asm.add(f["ball_frame"]["A"], name="half_A", color=cq.Color(*A_COLOUR))
    asm.add(f["ball_frame"]["B"], name="half_B", color=cq.Color(*B_COLOUR))
    asm.add(f["ball"], name="ball_42_67", color=cq.Color(*BALL_COLOUR))
    for lon, c in zip(EAR_LONS, f["clips_ball_frame"]):
        asm.add(c, name=f"clip_lon_{lon:.0f}", color=cq.Color(*CLIP_COLOUR))
    asm.save(str(OUT_DIR / FILES["asm"]))
    print("wrote " + ", ".join(FILES.values()))


# --------------------------------------------------------------------------
# Checks (on the exported STL files)
# --------------------------------------------------------------------------
class Checker:
    def __init__(self):
        self.fails = []

    def ok(self, cond: bool, msg: str):
        print(("PASS  " if cond else "FAIL  ") + msg)
        if not cond:
            self.fails.append(msg)


FLIP_X = np.diag([1.0, -1.0, -1.0, 1.0])     # 180 degrees about X (its own inverse)


def lat_of(p):
    p = np.atleast_2d(p)
    return np.degrees(np.arcsin(np.clip(p[:, 2] / np.linalg.norm(p, axis=1), -1, 1)))


def bottom_area_expected(half: str) -> float:
    a = math.pi * (R_FLANGE ** 2 - R_CONTACT ** 2)
    y = np.linspace(-EAR_W / 2, EAR_W / 2, 20001)
    inside = np.trapezoid(np.sqrt(R_FLANGE ** 2 - y ** 2) - (R_FLANGE - EAR_ROOT_IN), y)
    a += len(EAR_LONS) * (EAR_W * (R_EAR_TIP - R_FLANGE + EAR_ROOT_IN) - inside)
    if half == "A":
        a -= math.pi * (MARK_HOLE_D / 2) ** 2
    return a


def check(f) -> list[str]:
    import trimesh
    c = Checker()
    dots, pads = f["dots"], f["pads"]
    m = {k: trimesh.load(str(OUT_DIR / FILES[k]), force="mesh") for k in ("A", "B", "clip")}
    ball = {}
    for h in ("A", "B"):
        ball[h] = m[h].copy()
        if h == "B":
            ball[h].apply_transform(FLIP_X)    # undo the print turn of half B

    print("\n=== 1. Watertight, one body ===")
    for k in ("A", "B", "clip"):
        t = m[k]
        nb = len(t.split(only_watertight=False))
        lo, hi = t.bounds
        c.ok(t.is_watertight and nb == 1 and t.volume > 0,
             f"{FILES[k]}: watertight={t.is_watertight} bodies={nb} volume={t.volume:.1f} mm^3 "
             f"({len(t.faces)} triangles); box X {lo[0]:.2f}..{hi[0]:.2f} Y {lo[1]:.2f}..{hi[1]:.2f} "
             f"Z {lo[2]:.2f}..{hi[2]:.2f}")

    print("\n=== 2. Print orientation: nothing below Z = 0, flat split face ===")
    for h in ("A", "B"):
        t = m[h]
        zmin = t.vertices[:, 2].min()
        down = t.face_normals[:, 2] < -0.9999
        on_bed = t.triangles_center[:, 2] < 1e-4
        area = t.area_faces[down & on_bed].sum()
        other = t.area_faces[down & ~on_bed].sum()
        exp = bottom_area_expected(h)
        c.ok(zmin > -1e-6 and abs(area - exp) / exp < 0.005 and other < 1e-6,
             f"half {h}: lowest vertex Z = {zmin:.6f}; area of the face on Z = 0: {area:.1f} mm^2 "
             f"(expected {exp:.1f}); other faces that point down flat: {other:.4f} mm^2")
    cz = m["clip"].vertices[:, 2]
    c.ok(abs(cz.min()) < 1e-6 and abs(cz.max() - CLIP_W) < 1e-6,
         f"clip: lowest vertex Z = {cz.min():.6f}, highest Z = {cz.max():.2f} (on its side)")

    print("\n=== 3. Ball fit (ball frame, surface sampled) ===")
    lim = R_CONTACT - BALL_FIT_TOL
    for h in ("A", "B"):
        pts, _ = trimesh.sample.sample_surface(ball[h], SURFACE_SAMPLES, seed=1)
        pts = np.vstack([pts, ball[h].vertices])
        r = np.linalg.norm(pts, axis=1)
        c.ok(r.min() >= lim, f"half {h}: nearest point to the ball centre {r.min():.4f} mm "
                             f"(limit {lim:.3f}; ball radius {R_BALL:.3f}; {len(pts)} points)")

    print("\n=== 4. Assembly: dot holes open, in the correct half, correct diameter ===")
    both = trimesh.util.concatenate([ball["A"], ball["B"]])
    o1 = np.zeros((1, 3))
    worst_d = 0.0
    for x in dots:
        u = x["u"]
        own, oth = ball[x["half"]], ball["B" if x["half"] == "A" else "A"]
        hit_own = bool(own.ray.intersects_any(o1, u[None])[0])
        hit_oth = bool(oth.ray.intersects_any(o1, u[None])[0])
        # Perpendicular frame around the axis
        e1 = np.cross(u, [0, 0, 1.0])
        e1 /= np.linalg.norm(e1)
        e2 = np.cross(u, e1)
        az = np.radians(np.arange(RAY_AZIMUTHS) * 360.0 / RAY_AZIMUTHS)
        perp = np.cos(az)[:, None] * e1 + np.sin(az)[:, None] * e2
        lo = np.zeros(RAY_AZIMUTHS)
        hi = np.full(RAY_AZIMUTHS, math.radians(hole_ang_r(x["d"], R_IN) + 3.0))
        for _ in range(30):
            mid = (lo + hi) / 2
            dirs = np.cos(mid)[:, None] * u + np.sin(mid)[:, None] * perp
            hit = both.ray.intersects_any(np.zeros((RAY_AZIMUTHS, 3)), dirs)
            lo = np.where(hit, lo, mid)
            hi = np.where(hit, mid, hi)
        rr = R_IN * np.sin(lo)
        h2 = RAY_AZIMUTHS // 2
        diam = rr[:h2] + rr[h2:]
        # Just outside the hole edge: the ray must hit the own half and not the other.
        b_out = math.radians(hole_ang_r(x["d"], R_OUT) + 1.0)
        dirs = math.cos(b_out) * u + math.sin(b_out) * perp
        ring_own = own.ray.intersects_any(np.zeros((RAY_AZIMUTHS, 3)), dirs).all()
        ring_oth = oth.ray.intersects_any(np.zeros((RAY_AZIMUTHS, 3)), dirs).any()
        err = max(abs(diam.min() - x["d"]), abs(diam.max() - x["d"]))
        worst_d = max(worst_d, err)
        c.ok((not hit_own) and (not hit_oth) and err <= HOLE_D_TOL and ring_own and not ring_oth,
             f"dot {x['id']:2d} ({x['half']}, {x['size']:5s} {x['d']:.1f}): axis ray free; free diameter at "
             f"the inside surface {diam.min():.3f}..{diam.max():.3f}; ring just outside the hole hits "
             f"half {x['half']}: {ring_own}, other half: {ring_oth}")
    print(f"      largest diameter error {worst_d:.3f} mm (limit {HOLE_D_TOL})")

    print("\n=== 5. Random directions: no unplanned opening ===")
    rng = np.random.default_rng(RANDOM_SEED)
    acc = []
    while len(acc) < RANDOM_RAYS:
        v = rng.normal(size=3)
        v /= np.linalg.norm(v)
        la = abs(lat_of(v)[0])
        if la < RANDOM_MARGIN or la > POLE_WINDOW_LAT - RANDOM_MARGIN:
            continue
        if any(ang(v, x["u"]) < hole_ang_r(x["d"], R_IN) + RANDOM_MARGIN for x in dots):
            continue
        acc.append(v)
    acc = np.array(acc)
    hit = both.ray.intersects_any(np.zeros_like(acc), acc)
    c.ok(hit.all(), f"{hit.sum()} of {len(acc)} rays hit the shell")

    print("\n=== 6. Ears stack; clip (revision 2) fits ===")
    from shapely.geometry import Polygon
    outline, foot = {}, {}
    for h in ("A", "B"):
        sec = ball[h].section(plane_origin=[0, 0, EAR_T / 2 * (1 if h == "A" else -1)],
                              plane_normal=[0, 0, 1])
        rings = [Polygon(d[:, :2]) for d in sec.discrete]
        outline[h] = max(rings, key=lambda q: q.area)      # outer outline: flange and ears
        v = ball[h].vertices
        foot[h] = (v[np.hypot(v[:, 0], v[:, 1]) > R_FLANGE + 0.01, 2].min(),
                   v[np.hypot(v[:, 0], v[:, 1]) > R_FLANGE + 0.01, 2].max())
    hd = outline["A"].exterior.hausdorff_distance(outline["B"].exterior)
    xa = outline["A"].symmetric_difference(outline["B"]).area
    ear_w, ear_reach = [], []
    for lon in EAR_LONS:
        cs, sn = math.cos(math.radians(lon)), math.sin(math.radians(lon))
        q = np.array(outline["A"].exterior.coords)
        rad, tan = q[:, 0] * cs + q[:, 1] * sn, -q[:, 0] * sn + q[:, 1] * cs
        sel = (rad > R_FLANGE + 0.01) & (np.abs(tan) < EAR_W)
        ear_w.append(tan[sel].max() - tan[sel].min())
        ear_reach.append(rad[sel].max() - R_FLANGE)
    stack = foot["A"][1] - foot["B"][0]
    c.ok(hd <= EAR_STACK_TOL and abs(foot["A"][0]) < 1e-6 and abs(foot["B"][1]) < 1e-6,
         f"outline of flange and ears, A against B (ball frame): largest distance {hd:.4f} mm, "
         f"area that differs {xa:.4f} mm^2; ears {', '.join(f'{w:.3f}' for w in ear_w)} wide, "
         f"reach {', '.join(f'{r:.3f}' for r in ear_reach)}; ear Z: A {foot['A'][0]:.3f}..{foot['A'][1]:.3f}, "
         f"B {foot['B'][0]:.3f}..{foot['B'][1]:.3f}; stack {stack:.3f}")
    cl = m["clip"]
    ear_w, ear_reach, st = min(ear_w), max(ear_reach), stack

    def free(x, axis):
        """Free distance through the point (x, 0, CLIP_W / 2) of the clip, along Y or Z."""
        org = np.array([[x, 0, CLIP_W / 2]] * 2, float)
        d = np.zeros((2, 3))
        d[0, axis], d[1, axis] = 1, -1
        locs, idx, _ = cl.ray.intersects_location(org, d, multiple_hits=False)
        if len(locs) != 2:
            return float("inf")
        return float(sum(np.linalg.norm(l - org[i]) for l, i in zip(locs, idx)))

    jaw = free(sum(CLIP_RIDGE_X) / 2, 1)
    gap = free((CLIP_RIDGE_END_X + CLIP_GUIDE_START_X) / 2, 1)
    c.ok(abs(st - jaw - CLIP_GRIP) < 0.02 and abs(gap - st - CLIP_GAP_EXTRA) < 0.02,
         f"clip arms: gap at the ridges {jaw:.3f}, gap behind the ridges {gap:.3f}; stack {st:.3f}; "
         f"each arm bends {(st - jaw) / 2:.3f} on the nominal stack; clearance behind the ridges "
         f"{(gap - st) / 2:.3f} on each side")
    w_end = free(CLIP_TONGUE_X - 0.01, 2)
    w_start = free(CLIP_GUIDE_START_X + 0.01, 2)
    stop = bool(cl.contains([[CLIP_TONGUE_X + 0.01, 0, CLIP_W / 2]])[0])
    mouth = cl.bounds[0][0]
    c.ok(abs(w_end - ear_w - 2 * CLIP_GUIDE_FIT) < 0.03 and w_start > w_end + 1.0
         and abs(CLIP_TONGUE_X - ear_reach) < 0.02 and stop and mouth >= 0.5
         and CLIP_GUIDE_START_X > CLIP_RIDGE_END_X,
         f"clip guides: free width {w_end:.3f} at the tongue (ears {ear_w:.3f} wide: {(w_end - ear_w) / 2:.3f} "
         f"on each side) and {w_start:.3f} where the guides start (X = {CLIP_GUIDE_START_X:.2f}); the tips of "
         f"the ears stop on the tongue at X = {CLIP_TONGUE_X:.2f}; arm tips {mouth:.2f} from the flange")
    iv = ivr = 0.0
    for cb, cr in zip(f["clips_no_ridge_ball_frame"], f["clips_ball_frame"]):
        for h in ("A", "B"):
            iv += abs(cb.intersect(f["ball_frame"][h]).Volume())
            ivr += abs(cr.intersect(f["ball_frame"][h]).Volume())
    c.ok(iv < 0.01 and 0.1 < ivr < 12.0,
         f"clips in the assembly: overlap with the halves {iv:.4f} mm^3 without the ridges; "
         f"{ivr:.2f} mm^3 with the ridges (the arms are not bent in the model)")
    lo, hi = cl.bounds
    c.ok(hi[1] - lo[1] <= CLIP_OUT_T + 1e-6 and abs(lo[1] + hi[1]) < 1e-6,
         f"clip: {hi[0] - lo[0]:.2f} long (radial), {hi[1] - lo[1]:.2f} across the ears, "
         f"{hi[2] - lo[2]:.2f} wide (tangential)")

    print("\n=== 7. Clearances between features; overhang ===")
    for kind in ("lip", "flange", "window", "pad", "hole"):
        rows = [g for g in f["gaps"] if g[0].startswith(kind)]
        w = min(rows, key=lambda g: g[2])
        c.ok(w[2] >= FEATURE_GAP_MIN, f"hole edge to {kind}: smallest {w[2]:.2f} mm (dot {w[1]} to {w[0]}); "
                                      f"limit {FEATURE_GAP_MIN}")
    for h in ("A", "B"):
        p = pads[h]
        c.ok(p["min_clear"] >= PAD_HOLE_MIN and p["max_gap"] <= PAD_GAP_MAX,
             f"pads of half {h}: lat {p['lat']:+.0f}, lon {', '.join(f'{x:.1f}' for x in p['lons'])}; "
             f"radius {p['r']:.1f}{' (REDUCED)' if p['reduced'] else ''}; pad edge to hole edge "
             f"{p['min_clear']:.1f} deg or more; largest longitude gap {p['max_gap']:.1f} deg")
    for h in ("A", "B"):
        t = m[h]
        n = t.face_normals
        cen = t.triangles_center
        a = np.degrees(np.arcsin(np.clip(-n[:, 2], -1, 1)))
        cb = cen.copy()
        if h == "B":
            cb[:, 1:] *= -1
        ub = cb / np.linalg.norm(cb, axis=1)[:, None]
        rb = np.linalg.norm(cb, axis=1)
        ex = np.zeros(len(t.faces), bool)
        for x in dots:
            if x["half"] != h:
                continue
            lim_a = math.cos(math.radians(hole_ang_r(x["d"], R_OUT) + 0.5))
            ex |= (ub @ x["u"] > lim_a) & (rb < R_OUT + 0.05)
        p = pads[h]
        for lon in p["lons"]:
            ex |= (ub @ unit(p["lat"], lon) > math.cos(math.radians(p["r"] + 0.3))) & (rb < R_IN + PAD_OVERLAP + 0.02)
        bed = cen[:, 2] < 1e-4
        ok_set = ~ex & ~bed
        wa = a[ok_set].max()
        we = a[ex].max() if ex.any() else 0.0
        steep_ex = t.area_faces[ex & (a > OVERHANG_MAX)].sum()
        c.ok(wa <= OVERHANG_MAX + 1e-6,
             f"half {h}: worst overhang {wa:.2f} deg from the vertical outside the holes and pads "
             f"(limit {OVERHANG_MAX}); inside holes and pads {we:.2f} deg, area above {OVERHANG_MAX} deg "
             f"there {steep_ex:.2f} mm^2")
    a = np.degrees(np.arcsin(np.clip(-m["clip"].face_normals[:, 2], -1, 1)))
    a = a[m["clip"].triangles_center[:, 2] > 1e-4]
    c.ok(a.max() <= OVERHANG_MAX, f"clip: worst overhang {a.max():.2f} deg")

    print()
    if c.fails:
        print(f"{len(c.fails)} CHECK(S) FAILED:")
        for msg in c.fails:
            print("  - " + msg)
    print("ALL CHECKS PASSED" if not c.fails else "NOT ALL CHECKS PASSED")
    return c.fails


def print_summary(f):
    print(f"Ball radius {R_BALL:.3f}; contact radius {R_CONTACT:.3f}; inside of shell {R_IN:.3f}; "
          f"outside of shell {R_OUT:.3f}; flange to {R_FLANGE:.3f}; ear tip {R_EAR_TIP:.3f}")
    print(f"Nib (assumption) {NIB_MM} mm. Dot holes: diameter at the inside surface, at the outside surface:")
    for k, d in f["meta"]["dot_diameter_mm"].items():
        print(f"  {k:5s} {d:.1f} -> {2 * R_OUT * math.sin(math.radians(hole_ang_r(d, R_OUT))):.2f} "
              f"(nib {NIB_MM} mm: {'fits' if d > NIB_MM else 'DOES NOT FIT'})")
    for h in ("A", "B"):
        p = f["pads"][h]
        print(f"Pads of half {h}: lat {p['lat']:+.0f}, lon "
              + ", ".join(f"{lon:.1f} (clearance {cl:.1f} deg)" for lon, cl in zip(p["lons"], p["clear"])))


# --------------------------------------------------------------------------
# Pictures
# --------------------------------------------------------------------------
def render(f):
    import vtk

    def poly(shape, tol=0.02):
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

    def actors_for(items):
        out = []
        for shape, col, edges in items:
            pd = poly(shape)
            mp = vtk.vtkPolyDataMapper()
            mp.SetInputData(pd)
            a = vtk.vtkActor()
            a.SetMapper(mp)
            p = a.GetProperty()
            p.SetColor(*col)
            p.SetAmbient(0.3)
            p.SetDiffuse(0.75)
            p.SetSpecular(0.2)
            p.SetSpecularPower(20)
            out.append(a)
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
                ea.GetProperty().SetLineWidth(1.0)
                out.append(ea)
        return out

    def shot(name, actors, direction, up, labels=(), title=""):
        r = vtk.vtkRenderer()
        r.SetBackground(0.96, 0.96, 0.96)
        for a in actors:
            r.AddActor(a)
        kit = vtk.vtkLightKit()
        kit.SetKeyLightIntensity(0.9)
        kit.AddLightsToRenderer(r)
        w = vtk.vtkRenderWindow()
        w.SetOffScreenRendering(1)
        w.SetMultiSamples(4)
        w.AddRenderer(r)
        w.SetSize(RENDER_W, RENDER_H)
        cam = r.GetActiveCamera()
        d = np.array(direction, float) / np.linalg.norm(direction)
        cam.SetFocalPoint(0, 0, 0)
        cam.SetPosition(*(400 * d))
        cam.SetViewUp(*up)
        cam.ParallelProjectionOn()
        r.ResetCamera()
        cam.Zoom(1.15)
        r.ResetCameraClippingRange()
        w.Render()
        for txt, p3 in labels:
            r.SetWorldPoint(*p3, 1.0)
            r.WorldToDisplay()
            x, y, _ = r.GetDisplayPoint()
            t = vtk.vtkTextActor()
            t.SetInput(txt)
            tp = t.GetTextProperty()
            tp.SetFontSize(17)
            tp.BoldOn()
            tp.SetColor(0.0, 0.0, 0.0)
            tp.SetJustificationToCentered()
            tp.SetVerticalJustificationToCentered()
            tp.SetBackgroundColor(1.0, 1.0, 0.85)
            tp.SetBackgroundOpacity(0.9)
            t.SetDisplayPosition(int(x), int(y))
            r.AddViewProp(t)
        if title:
            t = vtk.vtkTextActor()
            t.SetInput(title)
            tp = t.GetTextProperty()
            tp.SetFontSize(16)
            tp.SetColor(0.1, 0.1, 0.1)
            t.SetDisplayPosition(12, RENDER_H - 50)
            r.AddViewProp(t)
        w.Render()
        flt = vtk.vtkWindowToImageFilter()
        flt.SetInput(w)
        flt.Update()
        wr = vtk.vtkPNGWriter()
        wr.SetFileName(str(OUT_DIR / name))
        wr.SetInputConnection(flt.GetOutputPort())
        wr.Write()
        print(f"wrote {name}")

    bf = f["ball_frame"]
    items = [(bf["A"], A_COLOUR, True), (bf["B"], B_COLOUR, True), (f["ball"], BALL_COLOUR, False)]
    items += [(cb, CLIP_COLOUR, True) for cb in f["clips_ball_frame"]]
    shot("ball-marking-jig-assembly.png", actors_for(items), (1.0, -1.6, 0.9), (0, 0, 1),
         title="Assembly: half A (blue, top), half B (brown), ball, two clips (revision 2)")

    # Each half from the outside, seen along its pole, with the dot numbers.
    def label_pos(x, flip):
        # The label is beside the hole, farther from the pole, so it does not cover the hole.
        la = x["lat"]
        s = 1 if la > 0 else -1
        p = (R_OUT + 1.0) * unit(la - s * (hole_ang_r(x["d"], R_OUT) + 5.5), x["lon"])
        if flip:
            p = p * np.array([1, -1, -1])
        return p

    for h, name in (("A", "ball-marking-jig-half-a-outside.png"), ("B", "ball-marking-jig-half-b-outside.png")):
        flip = h == "B"
        labels = [(str(x["id"]), label_pos(x, flip)) for x in f["dots"] if x["half"] == h]
        labels += [("ear 0", (R_FLANGE + EAR_REACH / 2 + 4.5) * np.array([1.0, 0, 0]) + np.array([0, 0, 3])),
                   ("ear 150", (R_FLANGE + EAR_REACH / 2 + 4.5) * np.array(
                       [math.cos(math.radians(150)), math.sin(math.radians(150)) * (-1 if flip else 1), 0]))]
        col = A_COLOUR if h == "A" else B_COLOUR
        ttl = (f"Half {h} from the outside, in the print orientation (seen from above).\n"
               + ("Ball frame: +Y is up in the picture." if h == "A" else
                  "Ball frame turned 180 deg about X: ball-frame +Y is down in the picture."))
        shot(name, actors_for([(f["print"][h], col, True)]), (0, 0, 1), (0, 1, 0), labels, ttl)

    render_section(f)


def render_section(f):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import trimesh
    from trimesh.intersections import mesh_plane

    dots, pads = f["dots"], f["pads"]
    pad_lon = pads["A"]["lons"][0]
    dot = max((x for x in dots if x["half"] == "A" and x["size"] == "large"), key=lambda x: x["lat"])
    halves = {}
    for h in ("A", "B"):
        t = trimesh.load(str(OUT_DIR / FILES[h]), force="mesh")
        if h == "B":
            t.apply_transform(FLIP_X)
        halves[h] = t

    def seg2d(t, lon, sign):
        e = unit(0, lon)
        n = np.array([-e[1], e[0], 0.0])
        s = mesh_plane(t, n, np.zeros(3))
        rad = s @ e
        keep = (rad > 1.0).all(axis=1)
        s = s[keep]
        return np.stack([sign * (s @ e), s[:, :, 2]], axis=-1)

    fig = plt.figure(figsize=(9.0, 6.4), dpi=100)
    ax = fig.add_axes([0.03, 0.08, 0.56, 0.84])
    z1 = fig.add_axes([0.63, 0.55, 0.35, 0.37])
    z2 = fig.add_axes([0.63, 0.08, 0.35, 0.37])
    cols = {"A": A_COLOUR, "B": B_COLOUR}
    th = np.linspace(0, 2 * math.pi, 721)
    for a in (ax, z1, z2):
        a.fill(R_BALL * np.cos(th), R_BALL * np.sin(th), color=(0.92, 0.92, 0.90), zorder=0)
        a.plot(R_BALL * np.cos(th), R_BALL * np.sin(th), color="0.5", lw=0.8)
        for h in ("A", "B"):
            for lon, sign in ((pad_lon, -1), (dot["lon"], 1)):
                for sgm in seg2d(halves[h], lon, sign):
                    a.plot(sgm[:, 0], sgm[:, 1], color=cols[h], lw=1.4)
        a.set_aspect("equal")
    ax.axhline(0, color="0.6", lw=0.6, ls="--")
    ax.axvline(0, color="0.6", lw=0.6, ls=":")
    ax.set_xlim(-38, 38)
    ax.set_ylim(-30, 30)
    ax.set_xticks([])
    ax.set_yticks([])
    ax.set_title(f"Section through the ball axis. Left: lon {pad_lon:.1f} (pad of half A). "
                 f"Right: lon {dot['lon']:.1f} (dot {dot['id']})", fontsize=8.5)
    kw = dict(fontsize=7.5, color="0.15")
    ax.text(0, 2, f"ball {BALL_D}", ha="center", **kw)
    ax.text(0, -2.5, "split plane Z = 0", ha="center", **kw)
    pw = R_OUT * math.cos(math.radians(POLE_WINDOW_LAT))
    ax.annotate("", (-pw, R_OUT * math.sin(math.radians(POLE_WINDOW_LAT)) + 1),
                (pw, R_OUT * math.sin(math.radians(POLE_WINDOW_LAT)) + 1),
                arrowprops=dict(arrowstyle="<->", lw=0.7))
    ax.text(0, R_OUT + 2.5, f"pole window above lat {POLE_WINDOW_LAT:.0f}", ha="center", **kw)
    u = unit(dot["lat"], 0)
    ax.plot([0, 29 * u[0]], [0, 29 * u[2]], color="0.4", lw=0.6, ls="-.")
    ax.annotate(f"dot {dot['id']}: hole {dot['d']:.1f} at the inside,\n{HOLE_HALF_ANGLE:.0f} deg half-angle",
                (R_OUT * u[0], R_OUT * u[2]), (21, 27), arrowprops=dict(arrowstyle="->", lw=0.6), **kw)
    pu = unit(PAD_LAT, 0)
    ax.annotate(f"pad, lat {PAD_LAT:.0f}\n(zoom 1)", (-R_CONTACT * pu[0], R_CONTACT * pu[2]), (-36, 27),
                arrowprops=dict(arrowstyle="->", lw=0.6), **kw)
    ax.annotate("seat lip, lat 0 to 5\n(zoom 2)", (-R_CONTACT, 1.0), (-37, 9),
                arrowprops=dict(arrowstyle="->", lw=0.6), **kw)
    ax.annotate(f"flange {FLANGE_W} wide,\n{FLANGE_T} thick", (R_FLANGE - 1, FLANGE_T), (26, 8),
                arrowprops=dict(arrowstyle="->", lw=0.6), **kw)
    ax.annotate(f"wall {WALL}", (R_OUT * unit(20, 0)[0], R_OUT * unit(20, 0)[2]), (29, 15),
                arrowprops=dict(arrowstyle="->", lw=0.6), **kw)
    ax.text(-37, -28, "Blue: half A. Brown: half B. Grey: ball. Dimensions in mm.", fontsize=7.5)

    # Zoom 1: pad
    c = np.array([-R_IN * pu[0], R_IN * pu[2]])
    z1.set_xlim(c[0] - 2.6, c[0] + 2.6)
    z1.set_ylim(c[1] - 2.0, c[1] + 2.0)
    z1.set_title("Zoom 1: pad (left section)", fontsize=8.5)
    for lat, txt, rr in ((PAD_LAT + PAD_R + 1.5, f"standoff {STANDOFF}", R_IN),
                         (PAD_LAT, f"pad clearance {PAD_CLEARANCE:.2f}", R_CONTACT)):
        uu = unit(lat, 0)
        p0 = np.array([-R_BALL * uu[0], R_BALL * uu[2]])
        p1 = np.array([-rr * uu[0], rr * uu[2]])
        z1.annotate("", p1, p0, arrowprops=dict(arrowstyle="<->", lw=0.7, shrinkA=0, shrinkB=0))
        z1.annotate(txt, (p0 + p1) / 2, (p0 + p1) / 2 + np.array([0.3, -0.9 if lat == PAD_LAT else 0.6]),
                    arrowprops=dict(arrowstyle="-", lw=0.4), **kw)
    z1.set_xticks([])
    z1.set_yticks([])
    # Zoom 2: lip
    z2.set_xlim(-R_OUT - 4.2, -R_IN + 3.3)
    z2.set_ylim(-1.8, 3.6)
    z2.set_title("Zoom 2: seat lip and flange (left section)", fontsize=8.5)
    p0 = np.array([-R_BALL, 1.0])
    p1 = np.array([-R_CONTACT, 1.0])
    z2.annotate(f"lip at radius {R_CONTACT:.3f}\n(clearance {PAD_CLEARANCE:.2f})", p1, (-R_IN + 0.3, 2.6),
                arrowprops=dict(arrowstyle="->", lw=0.5), **kw)
    lp = np.array([-R_IN * math.cos(math.radians(LIP_LAT)), R_IN * math.sin(math.radians(LIP_LAT))])
    z2.annotate(f"lip ends at lat {LIP_LAT:.0f}", lp, (-R_OUT - 4.0, 3.0),
                arrowprops=dict(arrowstyle="->", lw=0.5), **kw)
    z2.annotate("", (-R_FLANGE, -0.6), (-R_OUT, -0.6),
                arrowprops=dict(arrowstyle="<->", lw=0.6, shrinkA=0, shrinkB=0))
    z2.text(-R_FLANGE + 0.2, -1.4, f"{FLANGE_W}", **kw)
    z2.set_xticks([])
    z2.set_yticks([])
    out = OUT_DIR / "ball-marking-jig-section.png"
    fig.savefig(out, dpi=100)
    plt.close(fig)
    print(f"wrote {out.name}")


def render_clip():
    """Two sections of the clip on the stacked ears (print frame of the clip)."""
    import trimesh
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Polygon as Patch, Rectangle

    cl = trimesh.load(str(OUT_DIR / FILES["clip"]), force="mesh")
    fig, axs = plt.subplots(1, 2, figsize=(11, 4.6))
    kw = dict(fontsize=8)
    views = ((axs[0], [0, 0, 1], (0, 1), "Section across the ears (the profile that is on the print bed)"),
             (axs[1], [0, 1, 0], (0, 2), "Section in the split plane (seen from half A)"))
    for ax, normal, (i, j), title in views:
        sec = cl.section(plane_origin=[0, 0, CLIP_W / 2] if normal[2] else [0, 0, 0], plane_normal=normal)
        for d in sec.discrete:
            ax.add_patch(Patch(d[:, [i, j]], closed=True, facecolor=CLIP_COLOUR, edgecolor="k", lw=0.6))
        ax.set_aspect("equal")
        ax.set_xlim(-6, CLIP_HEAD_X + 2)
        ax.set_title(title, fontsize=9)
        ax.set_xlabel("distance from the edge of the flange (mm)", **kw)
        ax.tick_params(labelsize=7)
    a, b = axs
    a.add_patch(Rectangle((-5, 0), 5 + EAR_REACH, EAR_T, facecolor=A_COLOUR, alpha=0.55, edgecolor="k", lw=0.5))
    a.add_patch(Rectangle((-5, -EAR_T), 5 + EAR_REACH, EAR_T, facecolor=B_COLOUR, alpha=0.55, edgecolor="k", lw=0.5))
    a.set_ylim(-7.5, 7.5)
    a.text(-4.6, 0.6, "ear of half A", color="w", **kw)
    a.text(-4.6, -1.4, "ear of half B", color="w", **kw)
    a.annotate("ridge: the arms clamp here", (sum(CLIP_RIDGE_X) / 2, CLIP_JAW / 2), (-5.5, 5.8),
               arrowprops=dict(arrowstyle="->", lw=0.5), **kw)
    a.annotate("spring arm", (6.0, CLIP_OUT_T / 2), (4.0, 5.8), arrowprops=dict(arrowstyle="->", lw=0.5), **kw)
    a.annotate("tongue", (CLIP_TONGUE_X + 1.5, 0), (9.0, -6.3), arrowprops=dict(arrowstyle="->", lw=0.5), **kw)
    a.annotate("pull tab", (CLIP_HEAD_X - 1.2, CLIP_OUT_T / 2), (14.5, 5.8),
               arrowprops=dict(arrowstyle="->", lw=0.5), **kw)
    a.text(-5.5, -6.9, "The arms are not bent in the picture: each ridge is 0.2 mm in the ear.", **kw)
    b.add_patch(Rectangle((-5, CLIP_W / 2 - EAR_W / 2), 5 + EAR_REACH, EAR_W, facecolor=A_COLOUR, alpha=0.55,
                          edgecolor="k", lw=0.5))
    b.set_ylim(-1.5, CLIP_W + 1.5)
    b.text(-4.6, CLIP_W / 2 - 0.3, "ear (10 mm wide)", color="w", **kw)
    b.annotate(f"guides: {CLIP_GUIDE_FIT} mm from\nthe ear on each side",
               (CLIP_TONGUE_X - 0.6, CLIP_W / 2 + EAR_W / 2 + 0.7), (10.0, CLIP_W / 2 - 1.0), color="w",
               arrowprops=dict(arrowstyle="->", lw=0.5, color="w"), **kw)
    b.annotate("", (CLIP_TONGUE_X - 0.6, CLIP_W / 2 - EAR_W / 2 - 0.7), (11.5, CLIP_W / 2 - 1.2),
               arrowprops=dict(arrowstyle="->", lw=0.5, color="w"))
    b.set_ylabel("height on the print bed (mm)", **kw)
    fig.tight_layout()
    out = OUT_DIR / "ball-marking-jig-clip-r2.png"
    fig.savefig(out, dpi=100)
    plt.close(fig)
    print(f"wrote {out.name}")


def main() -> int:
    f = build()
    print_summary(f)
    export_all(f)
    if "--render" in sys.argv:
        render(f)
        render_clip()
    fails = check(f)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
