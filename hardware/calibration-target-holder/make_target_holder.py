"""Make the print file of the holder for the camera calibration target.

The holder is a foot. Print two. The target (230 mm x 182 mm x 5 mm, long edge down) leans
back against the two feet at a known angle. No part of a foot is in front of the pattern.

The profile is in the plane (y, z): y is from the front face of the foot (the side of the
cameras) to the rear, z is up from the floor. The part is the profile, extruded along x.
Print it with the profile on the print bed: then the angle comes from the X and Y axes of
the printer, and the part needs no supports.

Run: python make_target_holder.py   (needs numpy; opencv for the picture)
"""

from __future__ import annotations

import json
import math
import struct
from pathlib import Path

import numpy as np

# --- PARAMETERS (mm, degrees) ---------------------------------------------------------------
LEAN_DEG = 10.0  # the target leans back by this angle from the vertical
WIDTH = 20.0  # the extrusion (x) of one foot
BASE_LENGTH = 75.0  # y of the base
BASE_REAR_HEIGHT = 5.0  # z of the base at its rear end
CORNER = (20.0, 8.0)  # (y, z) of the rear bottom edge of the target
SEAT_LENGTH = 8.0  # the seat under the bottom edge of the target (the target is 5 mm)
REST_LENGTH = 90.0  # the rest behind the target, along the target
REST_TOP_THICKNESS = 6.0
TARGET_THICKNESS = 5.0
TARGET_HEIGHT = 182.0  # the short side of the plate
TARGET_MARGIN = 7.0  # the white border of the plate

HERE = Path(__file__).resolve().parent


def profile() -> tuple[np.ndarray, dict[str, float]]:
    """The outline of the profile (counter-clockwise) and the numbers for the user."""
    a = math.radians(LEAN_DEG)
    up = np.array([math.sin(a), math.cos(a)])  # along the target, up and to the rear
    front = np.array([-math.cos(a), math.sin(a)])  # along the seat, to the front
    c = np.array(CORNER)
    seat_front = c + SEAT_LENGTH * front
    rest_top = c + REST_LENGTH * up
    rest_top_rear = rest_top - REST_TOP_THICKNESS * front
    outline = np.array(
        [
            (0.0, 0.0),
            (c[0], 0.0),  # on the bottom edge, below the corner: the two convex parts meet here
            (BASE_LENGTH, 0.0),
            (BASE_LENGTH, BASE_REAR_HEIGHT),
            rest_top_rear,
            rest_top,
            c,
            seat_front,
            (0.0, seat_front[1]),
        ]
    )
    face_bottom = c + TARGET_THICKNESS * front  # the bottom edge of the pattern face
    face_centre = face_bottom + (TARGET_HEIGHT / 2) * up
    pattern_bottom = face_bottom + TARGET_MARGIN * up
    centre_of_mass = c + (TARGET_THICKNESS / 2) * front + (TARGET_HEIGHT / 2) * up
    numbers = {
        "lean_deg": LEAN_DEG,
        "foot_width_mm": WIDTH,
        "front_face_height_mm": round(float(seat_front[1]), 3),
        "pattern_face_bottom_edge_y_mm": round(float(face_bottom[0]), 3),
        "pattern_face_bottom_edge_z_mm": round(float(face_bottom[1]), 3),
        "pattern_face_centre_y_mm": round(float(face_centre[0]), 3),
        "pattern_face_centre_z_mm": round(float(face_centre[1]), 3),
        "first_square_row_bottom_y_mm": round(float(pattern_bottom[0]), 3),
        "first_square_row_bottom_z_mm": round(float(pattern_bottom[1]), 3),
        "target_centre_of_mass_y_mm": round(float(centre_of_mass[0]), 3),
        "base_length_mm": BASE_LENGTH,
    }
    return outline, numbers


# The two convex parts of the outline, as indices into the outline.
PARTS = ((0, 1, 6, 7, 8), (1, 2, 3, 4, 5, 6))


def check_profile(outline: np.ndarray) -> None:
    for part in PARTS:
        pts = outline[list(part)]
        for i in range(len(pts)):
            p, q, r = pts[i], pts[(i + 1) % len(pts)], pts[(i + 2) % len(pts)]
            cross = (q[0] - p[0]) * (r[1] - q[1]) - (q[1] - p[1]) * (r[0] - q[0])
            assert cross > 1e-9, f"part {part} is not convex at {q}"
    assert outline[:, 1].min() == 0.0
    assert 0.0 < profile()[1]["target_centre_of_mass_y_mm"] < BASE_LENGTH - 30.0, "not stable"


def mesh(outline: np.ndarray) -> np.ndarray:
    """Triangles (n, 3, 3) of the extrusion. x is the extrusion, the profile is (y, z)."""
    n = len(outline)
    lo = np.column_stack([np.zeros(n), outline])
    hi = np.column_stack([np.full(n, WIDTH), outline])
    tris = []
    for part in PARTS:
        for i in range(1, len(part) - 1):
            a, b, c = part[0], part[i], part[i + 1]
            tris.append((lo[a], lo[b], lo[c]))
            tris.append((hi[a], hi[c], hi[b]))
    for i in range(n):
        j = (i + 1) % n
        tris.append((lo[i], hi[i], hi[j]))
        tris.append((lo[i], hi[j], lo[j]))
    # (y, z) counter-clockwise has its normal to +x: turn each triangle so that the normals
    # point to the outside.
    return np.array(tris)[:, ::-1]


def check_mesh(tris: np.ndarray) -> float:
    """Each edge is in two triangles, in opposite directions. Returns the volume (mm3)."""
    key = {}
    edges: dict[tuple[int, int], int] = {}
    for tri in tris:
        ids = [key.setdefault(tuple(np.round(v, 6)), len(key)) for v in tri]
        for i in range(3):
            e = (ids[i], ids[(i + 1) % 3])
            edges[e] = edges.get(e, 0) + 1
    for (a, b), count in edges.items():
        assert count == 1 and edges.get((b, a)) == 1, "the mesh is not closed"
    volume = float(np.einsum("ij,ij->i", tris[:, 0], np.cross(tris[:, 1], tris[:, 2])).sum() / 6)
    assert volume > 0, "the normals point to the inside"
    return volume


def write_stl(path: Path, tris: np.ndarray) -> None:
    with path.open("wb") as f:
        f.write(b"FlopShot calibration target holder".ljust(80, b" "))
        f.write(struct.pack("<I", len(tris)))
        for tri in tris:
            normal = np.cross(tri[1] - tri[0], tri[2] - tri[0])
            normal = normal / np.linalg.norm(normal)
            f.write(struct.pack("<12fH", *normal, *tri.ravel(), 0))


def write_picture(path: Path, outline: np.ndarray, numbers: dict[str, float]) -> None:
    import cv2

    scale, pad = 5, 40
    h = int(TARGET_HEIGHT * scale) + 2 * pad + 60
    w = int((BASE_LENGTH + 20) * scale) + 2 * pad

    def px(p):
        return (int(pad + p[0] * scale), int(h - pad - p[1] * scale))

    img = np.full((h, w, 3), 255, np.uint8)
    cv2.fillPoly(img, [np.array([px(p) for p in outline])], (90, 90, 90))
    a = math.radians(LEAN_DEG)
    up = np.array([math.sin(a), math.cos(a)])
    front = np.array([-math.cos(a), math.sin(a)])
    c = np.array(CORNER)
    board = [c, c + TARGET_THICKNESS * front, c + TARGET_THICKNESS * front + TARGET_HEIGHT * up,
             c + TARGET_HEIGHT * up]
    cv2.polylines(img, [np.array([px(p) for p in board])], True, (0, 0, 200), 2)
    cv2.line(img, px((-5, 0)), px((BASE_LENGTH + 15, 0)), (0, 0, 0), 1)
    text = [
        f"target leans back {LEAN_DEG:g} deg (red)",
        f"pattern face, bottom edge: {numbers['pattern_face_bottom_edge_y_mm']:.1f} mm behind the front face",
        f"pattern face centre: {numbers['pattern_face_centre_z_mm']:.1f} mm above the floor",
        "cameras on the left; measure to the front face (left side)",
    ]
    for i, t in enumerate(text):
        cv2.putText(img, t, (10, 22 + 22 * i), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 0), 1, cv2.LINE_AA)
    cv2.imwrite(str(path), img)


def main() -> None:
    outline, numbers = profile()
    check_profile(outline)
    tris = mesh(outline)
    numbers["volume_cm3"] = round(check_mesh(tris) / 1000, 2)
    numbers["profile_size_mm"] = [round(float(v), 2) for v in outline.max(axis=0)]
    write_stl(HERE / "calibration-target-holder.stl", tris)
    (HERE / "holder.json").write_text(json.dumps(numbers, indent=1) + "\n", encoding="utf-8")
    write_picture(HERE / "calibration-target-holder-profile.png", outline, numbers)
    print(json.dumps(numbers, indent=1))


if __name__ == "__main__":
    main()
