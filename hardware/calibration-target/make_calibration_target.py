#!/usr/bin/env python3
"""Make the print files for the FlopShot camera-calibration target.

The target is a flat ChArUco board for OpenCV, printed in two colours
(white + black filament). The script makes two variants:
  "bottom": the pattern face is the BOTTOM face of the plate (z = 0). It lies
            on the print bed, so it comes out flat and smooth.
  "top":    the pattern face is the TOP face of the plate (z = THICK).
The black colour is an inlay INLAY deep from the pattern face; the rest of
the plate is white.

Run:  python3 make_calibration_target.py
Needs: opencv-contrib-python-headless (cv2.aruco), shapely, trimesh,
       manifold3d, numpy.

All dimensions are in millimetres. Change the values in PARAMETERS and run
the script again.

Coordinates
  Face coordinates: u to the right, v DOWN, as a camera looking at the
  finished pattern face sees it.
  "bottom": x = MARGIN + u, y = MARGIN + v, z = 0 is the face. Turn the
  finished part over about its x axis ((x, y, z) -> (x, -y, -z)) and the face
  is seen from above with u to the right and v down. Seen from above in the
  slicer, through the part, the pattern looks mirrored. That is intended.
  "top": x = MARGIN + u, y = PLATE_H - MARGIN - v, z = THICK is the face.
  Seen from above in the slicer (x right, y up) the pattern reads correctly,
  not mirrored.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import cv2
import manifold3d as mf
import numpy as np
import shapely
import trimesh
from shapely.geometry import MultiPolygon, Polygon, box
from shapely.ops import unary_union

# --------------------------------------------------------------------------
# PARAMETERS
# --------------------------------------------------------------------------
SQUARES_X = 9             # chessboard squares across (u)
SQUARES_Y = 7             # chessboard squares down (v)
SQUARE = 24.0             # square side
MARKER = 18.0             # ArUco marker side (incl. its 1-cell black border)
CELL = 3.0                # one marker bit; a square is 8 cells, a marker 6
DICT_NAME = "DICT_4X4_50" # ArUco dictionary
MARGIN = 7.0              # white border around the pattern
THICK = 5.0               # plate thickness
INLAY = 0.6               # depth of the black colour from the face
SHRINK = 0.01             # black region is shrunk by this, so corner-touching blacks do not touch

FACE_PX_PER_MM = 10       # resolution of calibration-target-face.png
PRINT_VIEW_PX_PER_MM = 3  # resolution of calibration-target-print-view.png
REF_PX_PER_CELL = 10      # resolution of the OpenCV reference picture

FOCAL_PX = 1333.3         # realism test: camera focal length in pixels
TEST_DISTANCES = (0.5, 0.7)  # realism test: camera distances in metres
TEST_CANVAS = (1280, 800)    # realism test: camera picture size (w, h)
TEST_BLUR_SIGMA = 1.0
TEST_NOISE_SIGMA = 3.0
TEST_SEED = 12345

OUT_DIR = Path(__file__).resolve().parent
FACES = ("bottom", "top")  # the variants; the script makes both

# Derived
PATTERN_W = SQUARES_X * SQUARE          # 216
PATTERN_H = SQUARES_Y * SQUARE          # 168
PLATE_W = PATTERN_W + 2 * MARGIN        # 230
PLATE_H = PATTERN_H + 2 * MARGIN        # 182
N_COLS = round(PATTERN_W / CELL)        # 72
N_ROWS = round(PATTERN_H / CELL)        # 56


# --------------------------------------------------------------------------
# Pattern
# --------------------------------------------------------------------------
def make_board() -> cv2.aruco.CharucoBoard:
    dictionary = cv2.aruco.getPredefinedDictionary(getattr(cv2.aruco, DICT_NAME))
    board = cv2.aruco.CharucoBoard((SQUARES_X, SQUARES_Y), SQUARE, MARKER, dictionary)
    board.setLegacyPattern(False)   # OpenCV's default (non-legacy) pattern
    return board


def cell_matrix(board) -> np.ndarray:
    """N_ROWS x N_COLS bool matrix, True = black. Row 0 is the top (v = 0)."""
    for name, val in [("SQUARE", SQUARE), ("MARKER", MARKER)]:
        if abs(val / CELL - round(val / CELL)) > 1e-9:
            raise ValueError(f"{name} is not a whole number of cells")
    if round((SQUARE - MARKER) / CELL) % 2:
        raise ValueError("the marker cannot be centred on whole cells")
    p = REF_PX_PER_CELL
    img = board.generateImage((N_COLS * p, N_ROWS * p), marginSize=0, borderBits=1)
    blocks = img.reshape(N_ROWS, p, N_COLS, p)
    lo = blocks.min(axis=(1, 3))
    hi = blocks.max(axis=(1, 3))
    if not np.all(lo == hi):
        bad = np.argwhere(lo != hi)
        raise AssertionError(f"{len(bad)} cells are not uniform in the reference picture, e.g. {bad[:5].tolist()}")
    centre = img[p // 2::p, p // 2::p]
    if not np.all(np.isin(centre, (0, 255))):
        raise AssertionError("reference picture has grey cells")
    return centre == 0


# --------------------------------------------------------------------------
# Solid model
# --------------------------------------------------------------------------
def face_to_xy(u, v, face: str):
    """Face coordinates (u, v) -> model (x, y) for the given variant."""
    if face == "bottom":
        return MARGIN + u, MARGIN + v
    return MARGIN + u, PLATE_H - MARGIN - v


def black_region(black: np.ndarray, face: str = "bottom"):
    """Union of all black cells in model x/y, shrunk by SHRINK (mitred corners)."""
    if face == "bottom":
        cells = [box(MARGIN + CELL * c, MARGIN + CELL * r, MARGIN + CELL * (c + 1), MARGIN + CELL * (r + 1))
                 for r, c in np.argwhere(black)]
    else:
        # top: v down on the face is y down in the model
        cells = [box(MARGIN + CELL * c, PLATE_H - MARGIN - CELL * (r + 1),
                     MARGIN + CELL * (c + 1), PLATE_H - MARGIN - CELL * r)
                 for r, c in np.argwhere(black)]
    region = unary_union(cells).buffer(-SHRINK, join_style="mitre", mitre_limit=10.0)
    return shapely.make_valid(region)


def polygons(geom) -> list[Polygon]:
    if isinstance(geom, Polygon):
        return [geom]
    if isinstance(geom, MultiPolygon):
        return list(geom.geoms)
    return [g for g in getattr(geom, "geoms", []) if isinstance(g, Polygon)]


def to_cross_section(region) -> mf.CrossSection:
    contours = []
    for poly in polygons(region):
        contours.append(np.asarray(shapely.geometry.polygon.orient(poly, 1.0).exterior.coords)[:-1])
        for hole in shapely.geometry.polygon.orient(poly, 1.0).interiors:
            contours.append(np.asarray(hole.coords)[:-1])
    # Outlines counter-clockwise, holes clockwise (positive fill rule).
    return mf.CrossSection(contours)


def to_trimesh(m: mf.Manifold) -> trimesh.Trimesh:
    mesh = m.to_mesh()
    return trimesh.Trimesh(vertices=np.asarray(mesh.vert_properties)[:, :3],
                           faces=np.asarray(mesh.tri_verts), process=True)


def make_bodies(region, face: str = "bottom"):
    black = to_cross_section(region).extrude(INLAY)
    if face == "top":
        black = black.translate((0.0, 0.0, THICK - INLAY))   # inlay at the top face
    plate = mf.Manifold.cube((PLATE_W, PLATE_H, THICK))
    white = plate - black
    return white, black


# --------------------------------------------------------------------------
# Pictures
# --------------------------------------------------------------------------
def face_triangles(mesh: trimesh.Trimesh, z: float, normal_sign: float) -> np.ndarray:
    tri = mesh.triangles
    flat = np.all(np.abs(tri[:, :, 2] - z) < 1e-6, axis=1)
    flat &= np.sign(mesh.face_normals[:, 2]) == normal_sign
    return tri[flat]


def fill_triangles(canvas: np.ndarray, tris_px: np.ndarray, value: int):
    """Fill triangles given in pixel-edge units (pixel k covers [k, k+1))."""
    shift = 8
    # OpenCV puts pixel centres on whole numbers, so move by half a pixel.
    pts = np.round((tris_px - 0.5) * (1 << shift)).astype(np.int32)
    cv2.fillPoly(canvas, list(pts), value, lineType=cv2.LINE_8, shift=shift)


def make_face_png(black_mesh: trimesh.Trimesh, face: str = "bottom") -> np.ndarray:
    """The pattern face as a camera sees it, made from the black MESH."""
    k = FACE_PX_PER_MM
    if face == "top":
        # top: no rotation; column = x, row = PLATE_H - y (y up)
        tris = face_triangles(black_mesh, THICK, +1.0)
        px = np.stack([tris[:, :, 0] * k, (PLATE_H - tris[:, :, 1]) * k], axis=2)
        img = np.full((round(PLATE_H * k), round(PLATE_W * k)), 255, np.uint8)
        fill_triangles(img, px, 0)
        return img
    turned = black_mesh.copy()
    turned.apply_transform(np.diag([1.0, -1.0, -1.0, 1.0]))   # proper rotation about x
    tris = face_triangles(turned, 0.0, +1.0)                   # face now on top, normal +z
    px = np.stack([tris[:, :, 0] * k, -tris[:, :, 1] * k], axis=2)   # column = x, row = -y_rotated (v down)
    img = np.full((round(PLATE_H * k), round(PLATE_W * k)), 255, np.uint8)
    fill_triangles(img, px, 0)
    return img


def make_print_view(black_mesh: trimesh.Trimesh) -> np.ndarray:
    """The part as seen from ABOVE in the slicer, black inlay seen through the plate."""
    tris = face_triangles(black_mesh, INLAY, +1.0)
    k = PRINT_VIEW_PX_PER_MM
    px = np.stack([tris[:, :, 0] * k, (PLATE_H - tris[:, :, 1]) * k], axis=2)  # y up
    img = np.full((round(PLATE_H * k), round(PLATE_W * k)), 235, np.uint8)
    fill_triangles(img, px, 30)
    cv2.rectangle(img, (0, 0), (img.shape[1] - 1, img.shape[0] - 1), 120, 1)
    return img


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


def edges_over_two(mesh: trimesh.Trimesh) -> int:
    m = mesh.copy()
    m.merge_vertices()
    _, counts = np.unique(m.edges_sorted, axis=0, return_counts=True)
    return int(np.sum(counts > 2))


def winding_number(mesh: trimesh.Trimesh, p) -> float:
    """Generalised winding number of point p (about 1 inside, about 0 outside).
    Solid-angle sum (Van Oosterom-Strackee); no picture code, no ray test."""
    a, b, c = (mesh.triangles[:, i, :] - np.asarray(p, float) for i in range(3))
    la, lb, lc = (np.linalg.norm(t, axis=1) for t in (a, b, c))
    num = np.einsum("ij,ij->i", a, np.cross(b, c))
    den = (la * lb * lc + np.einsum("ij,ij->i", a, b) * lc
           + np.einsum("ij,ij->i", b, c) * la + np.einsum("ij,ij->i", c, a) * lb)
    return float(np.sum(2 * np.arctan2(num, den)) / (4 * np.pi))


def cell_is_black(black_cells: np.ndarray, u: float, v: float) -> bool:
    """Board colour at face point (u, v) from the cell matrix (white outside the pattern)."""
    c, r = int(np.floor(u / CELL)), int(np.floor(v / CELL))
    if 0 <= r < N_ROWS and 0 <= c < N_COLS:
        return bool(black_cells[r, c])
    return False


def detect(board, img: np.ndarray):
    det = cv2.aruco.CharucoDetector(board)
    ch_corners, ch_ids, mk_corners, mk_ids = det.detectBoard(img)
    n_mk = 0 if mk_ids is None else len(mk_ids)
    n_ch = 0 if ch_ids is None else len(ch_ids)
    return ch_corners, ch_ids, mk_corners, mk_ids, n_mk, n_ch


def marker_slots(board) -> dict[int, np.ndarray]:
    """Board marker id -> centre in face mm (u, v)."""
    return {int(i): np.asarray(c)[:, :2].mean(axis=0) for i, c in zip(board.getIds().ravel(), board.getObjPoints())}


def check(board, black_cells, white_m, black_m, white, black, face_img, face: str = "bottom",
          ref_face_img: np.ndarray | None = None) -> int:
    c = Checker()
    ids = board.getIds().ravel()
    png = FILES[face]["face_png"]
    print(f"\n##### Variant \"{face}\" #####")

    print("\n=== 1. Meshes ===")
    for name, m in [("white", white), ("black", black)]:
        lo, hi = m.bounds
        c.ok(m.is_watertight and m.volume > 0,
             f"{name}: watertight={m.is_watertight} volume={m.volume:.3f} mm3 triangles={len(m.faces)} "
             f"bbox x[{lo[0]:.3f},{hi[0]:.3f}] y[{lo[1]:.3f},{hi[1]:.3f}] z[{lo[2]:.3f},{hi[2]:.3f}]")
        print(f"      {name}: bodies={m.body_count}  edges shared by >2 faces after vertex merge: {edges_over_two(m)}")
    c.ok(white.body_count == 1, f"white mesh is a single body (bodies={white.body_count})")
    for name, m in [("white", white), ("black", black)]:
        c.ok(edges_over_two(m) == 0, f"{name}: no edge shared by more than two faces")
    z0, z1 = (0.0, INLAY) if face == "bottom" else (THICK - INLAY, THICK)
    blo, bhi = black.bounds
    c.ok(abs(blo[2] - z0) < 1e-6 and abs(bhi[2] - z1) < 1e-6,
         f"black z range [{blo[2]:.4f}, {bhi[2]:.4f}] = [{z0:g}, {z1:g}]")

    print("\n=== 2. Volumes ===")
    plate_v = PLATE_W * PLATE_H * THICK
    vw, vb = white.volume, black.volume
    err = abs(vw + vb - plate_v) / plate_v * 100
    c.ok(err < 0.01, f"white + black = {vw + vb:.3f} vs plate {plate_v:.3f} mm3 ({err:.5f} %)")
    n_black = int(black_cells.sum())
    exp_b = n_black * CELL * CELL * INLAY
    err = abs(vb - exp_b) / exp_b * 100
    c.ok(err < 0.5, f"black = {vb:.3f} vs {n_black} cells x {CELL*CELL:g} mm2 x {INLAY} mm = {exp_b:.3f} mm3 ({err:.3f} %)")
    vi = (white_m ^ black_m).volume()
    c.ok(vi < 0.01, f"white AND black intersection volume = {vi:.6f} mm3")

    print(f"\n=== 3. Detection on {png} ===")
    ch_c, ch_i, mk_c, mk_i, n_mk, n_ch = detect(board, face_img)
    found = set() if mk_i is None else set(int(i) for i in mk_i.ravel())
    slots = marker_slots(board)
    k = FACE_PX_PER_MM
    right_place = 0
    if mk_i is not None:
        for cs, i in zip(mk_c, mk_i.ravel()):
            # OpenCV: pixel centres on whole numbers, so mm = (px + 0.5) / k - MARGIN
            ctr = (np.asarray(cs).reshape(-1, 2).mean(axis=0) + 0.5) / k - MARGIN
            if int(i) in slots and np.linalg.norm(ctr - slots[int(i)]) < 1.0:
                right_place += 1
    c.ok(found == set(int(i) for i in ids) and right_place == len(ids) and n_mk == len(ids),
         f"markers found {n_mk} (expected {len(ids)}), right id at right place {right_place}")
    n_exp = (SQUARES_X - 1) * (SQUARES_Y - 1)
    c.ok(n_ch == n_exp, f"ChArUco corners found {n_ch} (expected {n_exp})")
    if n_ch:
        obj = board.getChessboardCorners()[:, :2]
        meas = (ch_c.reshape(-1, 2) + 0.5) / k - MARGIN
        errs = np.linalg.norm(meas - obj[ch_i.ravel()], axis=1)
        c.ok(errs.max() < 0.1, f"corner position error max {errs.max():.4f} mm, mean {errs.mean():.4f} mm "
             "(OpenCV puts pixel centres on whole numbers: mm = (px + 0.5) / 10 - MARGIN)")

    print("\n=== 4. Sensitivity: horizontally mirrored picture ===")
    mir = cv2.flip(face_img, 1)
    _, _, mk_c2, mk_i2, n_mk2, n_ch2 = detect(board, mir)
    right2 = 0
    if mk_i2 is not None:
        for cs, i in zip(mk_c2, mk_i2.ravel()):
            ctr = (np.asarray(cs).reshape(-1, 2).mean(axis=0) + 0.5) / k - MARGIN
            if int(i) in slots and np.linalg.norm(ctr - slots[int(i)]) < 1.0:
                right2 += 1
    ids2 = [] if mk_i2 is None else sorted(int(i) for i in mk_i2.ravel())
    c.ok(right2 == 0, f"mirrored: markers found {n_mk2} {ids2}, right id at right place {right2}, "
         f"ChArUco corners {n_ch2} -> no valid board")

    print("\n=== 5. Realism: blurred, noisy, small picture ===")
    rng = np.random.default_rng(TEST_SEED)
    W, H = TEST_CANVAS
    for d in TEST_DISTANCES:
        mm_per_px = d * 1000 / FOCAL_PX
        s = (1 / k) / mm_per_px
        small = cv2.resize(face_img, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
        canvas = np.full((H, W), 128, np.float64)
        y0, x0 = (H - small.shape[0]) // 2, (W - small.shape[1]) // 2
        canvas[y0:y0 + small.shape[0], x0:x0 + small.shape[1]] = small
        canvas = cv2.GaussianBlur(canvas, (0, 0), TEST_BLUR_SIGMA)
        canvas += rng.normal(0, TEST_NOISE_SIGMA, canvas.shape)
        cam = np.clip(np.round(canvas), 0, 255).astype(np.uint8)
        _, _, _, _, n_mk3, n_ch3 = detect(board, cam)
        c.ok(n_ch3 >= 0.9 * n_exp, f"{d} m ({mm_per_px:.3f} mm/px, board {small.shape[1]} x {small.shape[0]} px): "
             f"markers {n_mk3}/{len(ids)}, corners {n_ch3}/{n_exp}")

    print("\n=== 6. For the record ===")
    q = round(SQUARE / CELL)
    tl = "black" if black_cells[q // 2, q // 2] else "white"
    first = int(ids[0])
    print(f"      top-left square: {tl}; first marker id: {first} at face (u, v) = "
          f"({slots[first][0]:.1f}, {slots[first][1]:.1f}) mm")

    if face == "top":
        print("\n=== 7. Top variant: orientation from the mesh (no picture code) ===")
        zp = THICK - INLAY / 2
        # Marker id 0: centre (u, v) from the board, probe in its top-left black border cell.
        mu, mv = slots[first]
        bu, bv = mu - MARKER / 2 + CELL / 2, mv - MARKER / 2 + CELL / 2
        bx, by = face_to_xy(bu, bv, "top")
        mx, my = face_to_xy(mu, mv, "top")
        w = winding_number(black, (bx, by, zp))
        c.ok(cell_is_black(black_cells, bu, bv) and w > 0.5,
             f"marker {first}: centre (u, v) = ({mu:.1f}, {mv:.1f}) -> (x, y) = ({mx:.1f}, {my:.1f}); "
             f"border probe (u, v) = ({bu:.1f}, {bv:.1f}) -> ({bx:.1f}, {by:.1f}, {zp:.1f}): "
             f"cell matrix black, inside black mesh (winding {w:.3f})")
        # Top-left black square: u = v = SQUARE / 2.
        su = sv = SQUARE / 2
        sx, sy = face_to_xy(su, sv, "top")
        w = winding_number(black, (sx, sy, zp))
        c.ok(cell_is_black(black_cells, su, sv) and w > 0.5,
             f"top-left square (u, v) = ({su:g}, {sv:g}) -> ({sx:g}, {sy:g}, {zp:.1f}): "
             f"cell matrix black, inside black mesh (winding {w:.3f})")
        # Mirrored location x -> PLATE_W - x: must follow the board's real colour there.
        rx = PLATE_W - sx
        ru, rv = rx - MARGIN, sv
        exp = cell_is_black(black_cells, ru, rv)
        w = winding_number(black, (rx, sy, zp))
        c.ok((w > 0.5) == exp,
             f"mirrored point ({rx:g}, {sy:g}, {zp:.1f}) = face (u, v) = ({ru:g}, {rv:g}): "
             f"cell matrix {'black' if exp else 'white'}, mesh {'black' if w > 0.5 else 'white'} (winding {w:.3f})")

        print("\n=== 8. Top variant: face picture equals the bottom variant's ===")
        same = ref_face_img is not None and ref_face_img.shape == face_img.shape \
            and np.array_equal(ref_face_img, face_img)
        ndiff = -1 if ref_face_img is None or ref_face_img.shape != face_img.shape \
            else int(np.count_nonzero(ref_face_img != face_img))
        c.ok(same, f"{png} is pixel-identical to {FILES['bottom']['face_png']} (different pixels: {ndiff})")

    print(f"\n{'ALL CHECKS PASSED' if c.fails == 0 else f'{c.fails} CHECK(S) FAILED'} (variant \"{face}\")")
    return c.fails


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------
FILES = {
    "bottom": {"white_stl": "calibration-target-white.stl", "black_stl": "calibration-target-black.stl",
               "face_png": "calibration-target-face.png", "print_view_png": "calibration-target-print-view.png"},
    "top": {"white_stl": "calibration-target-top-white.stl", "black_stl": "calibration-target-top-black.stl",
            "face_png": "calibration-target-top-face.png"},
}


def build(black_cells: np.ndarray, face: str):
    """Make one variant: bodies, meshes and the face picture."""
    if face not in FACES:
        raise ValueError(f"face must be one of {FACES}")
    region = black_region(black_cells, face)
    white_m, black_m = make_bodies(region, face)
    white, black = to_trimesh(white_m), to_trimesh(black_m)
    return white_m, black_m, white, black, make_face_png(black, face)


def main() -> int:
    print(f"OpenCV {cv2.__version__}, manifold3d, trimesh {trimesh.__version__}, shapely {shapely.__version__}")
    print(f"pattern {PATTERN_W:g} x {PATTERN_H:g} mm, plate {PLATE_W:g} x {PLATE_H:g} x {THICK:g} mm, "
          f"cells {N_ROWS} rows x {N_COLS} cols")
    board = make_board()
    black_cells = cell_matrix(board)
    built = {}
    written = []
    for face in FACES:
        white_m, black_m, white, black, face_img = built[face] = build(black_cells, face)
        f = FILES[face]
        white.export(OUT_DIR / f["white_stl"])
        black.export(OUT_DIR / f["black_stl"])
        cv2.imwrite(str(OUT_DIR / f["face_png"]), face_img)
        written += [f["white_stl"], f["black_stl"], f["face_png"]]
        if face == "bottom":
            cv2.imwrite(str(OUT_DIR / f["print_view_png"]), make_print_view(black))
            written.append(f["print_view_png"])
    info = {
        # The same numbers in the form that the command flopshot-calibrate reads (--board).
        "board": {
            "kind": "charuco",
            "cols": SQUARES_X,
            "rows": SQUARES_Y,
            "square_m": SQUARE / 1000.0,
            "marker_m": MARKER / 1000.0,
            "dictionary": DICT_NAME,
            "legacy": False,
            "margin_m": MARGIN / 1000.0,
        },
        "squares_x": SQUARES_X, "squares_y": SQUARES_Y,
        "square_mm": SQUARE, "marker_mm": MARKER,
        "dictionary": DICT_NAME, "legacy_pattern": False,
        "margin_mm": MARGIN, "plate_mm": [PLATE_W, PLATE_H, THICK],
        "thickness_mm": THICK, "inlay_depth_mm": INLAY,
        "opencv_version": cv2.__version__,
        "marker_ids": [int(i) for i in board.getIds().ravel()],
        "variants": [
            {"name": "bottom", "pattern_face": "bottom", "pattern_face_z_mm": 0.0,
             "mapping": "x = margin + u, y = margin + v", **FILES["bottom"]},
            {"name": "top", "pattern_face": "top", "pattern_face_z_mm": THICK,
             "mapping": "x = margin + u, y = plate_h - margin - v", **FILES["top"]},
        ],
    }
    (OUT_DIR / "board.json").write_text(json.dumps(info, indent=2) + "\n")
    for n in written + ["board.json"]:
        print(f"wrote {n}")

    fails = 0
    for face in FACES:
        fails += check(board, black_cells, *built[face], face=face, ref_face_img=built["bottom"][4])
    print(f"\n{'ALL VARIANTS: ALL CHECKS PASSED' if fails == 0 else f'ALL VARIANTS: {fails} CHECK(S) FAILED'}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
