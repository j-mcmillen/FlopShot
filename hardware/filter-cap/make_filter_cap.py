#!/usr/bin/env python3
"""Make the print files for the FlopShot filter cap.

The cap goes on the front of the camera lens and holds a round 850 nm
band-pass filter in front of the lens. All parts are bodies of revolution:
the script turns a 2D profile about the lens axis and writes binary STL files.

Run:  python3 make_filter_cap.py
Needs: numpy. matplotlib is optional (cross-section drawing).

All dimensions are in millimetres. Change the values in PARAMETERS and run
the script again. Z = 0 is the front face of the cap. This face is on the
print bed. The lens goes into the cap from the top (+Z).
"""

from __future__ import annotations

import math
import struct
from pathlib import Path

import numpy as np

# --------------------------------------------------------------------------
# PARAMETERS
# --------------------------------------------------------------------------
LENS_BARREL_D = 14.0      # outside diameter of the lens front (measured by the owner, 11 December 2026)
FIT_CLEARANCES = (0.1, 0.2, 0.3)   # bore = LENS_BARREL_D + clearance; one STL for each value
WALL = 1.6                # wall thickness of the sleeve
GRIP = 5.0                # length of lens barrel inside the sleeve

FILTER_D = 12.4           # diameter of the filter disc (measured by the owner, 11 December 2026)
FILTER_T = 1.0            # thickness of the filter disc
POCKET_CLEARANCE_D = 0.2  # pocket diameter = FILTER_D + this value
POCKET_EXTRA_DEPTH = 0.05 # pocket depth = FILTER_T + this value (the disc is not clamped)

OPENING_D = 11.4          # clear opening at the front face of the disc
LIP_T = 0.6               # thickness of the front lip (3 layers of 0.2 mm)

RING_T = 0.6              # thickness of the retainer ring (3 layers of 0.2 mm)
RING_ID = 11.4            # inside diameter of the retainer ring
RING_OD_CLEARANCE = 0.3   # ring outside diameter = bore - this value

OUTER_CHAMFER = 0.4       # chamfer at the front outside edge (first layers)
LEAD_IN = 0.3             # chamfer at the mouth of the bore
SEGMENTS = 180            # facets around the axis

OUT_DIR = Path(__file__).resolve().parent


# --------------------------------------------------------------------------
# Geometry
# --------------------------------------------------------------------------
def cap_height() -> float:
    return LIP_T + FILTER_T + POCKET_EXTRA_DEPTH + RING_T + GRIP


def cap_profile(bore_d: float) -> list[tuple[float, float]]:
    """Closed profile (r, z) of the cap, counter-clockwise."""
    r_bore = bore_d / 2
    r_out = r_bore + WALL
    r_pocket = (FILTER_D + POCKET_CLEARANCE_D) / 2
    r_open = OPENING_D / 2
    z_disc = LIP_T                                   # front face of the disc
    z_shoulder = LIP_T + FILTER_T + POCKET_EXTRA_DEPTH
    h = cap_height()
    if not (r_open < r_pocket < r_bore):
        raise ValueError("opening < pocket < bore is not true: check the parameters")
    if r_open >= FILTER_D / 2 - 0.3:
        raise ValueError("the lip holds less than 0.3 mm of the disc edge")
    return [
        (r_open + LIP_T, 0.0),                 # front lip, 45 degree chamfer that opens to the front
        (r_out - OUTER_CHAMFER, 0.0),
        (r_out, OUTER_CHAMFER),
        (r_out, h),
        (r_bore + LEAD_IN, h),
        (r_bore, h - LEAD_IN),
        (r_bore, z_shoulder),                  # shoulder: the ring or the lens rim stops here
        (r_pocket, z_shoulder),
        (r_pocket, z_disc),
        (r_open, z_disc),
    ]


def ring_profile(bore_d: float) -> list[tuple[float, float]]:
    """Closed profile (r, z) of the retainer ring, counter-clockwise."""
    r_in = RING_ID / 2
    r_out = (bore_d - RING_OD_CLEARANCE) / 2
    return [(r_in, 0.0), (r_out, 0.0), (r_out, RING_T), (r_in, RING_T)]


def revolve(profile: list[tuple[float, float]], segments: int = SEGMENTS) -> np.ndarray:
    """Turn a closed counter-clockwise (r, z) profile about the Z axis.

    Returns an array of triangles with the shape (n, 3, 3). Normals point out.
    """
    pts = np.asarray(profile, dtype=float)
    n = len(pts)
    ang = np.linspace(0.0, 2 * math.pi, segments, endpoint=False)
    cos, sin = np.cos(ang), np.sin(ang)
    grid = np.empty((n, segments, 3))
    grid[:, :, 0] = pts[:, 0:1] * cos
    grid[:, :, 1] = pts[:, 0:1] * sin
    grid[:, :, 2] = pts[:, 1:2]
    tris = []
    for i in range(n):
        j = (i + 1) % n
        for k in range(segments):
            m = (k + 1) % segments
            a, b, c, d = grid[i, k], grid[i, m], grid[j, k], grid[j, m]
            tris.append((a, b, c))
            tris.append((c, b, d))
    tris = np.asarray(tris)
    if signed_volume(tris) < 0:           # safety: make the normals point out
        tris = tris[:, ::-1, :]
    return tris


def signed_volume(tris: np.ndarray) -> float:
    return float(np.einsum("ij,ij->i", tris[:, 0], np.cross(tris[:, 1], tris[:, 2])).sum() / 6.0)


def write_stl(path: Path, tris: np.ndarray, name: str) -> None:
    normals = np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0])
    length = np.linalg.norm(normals, axis=1)
    length[length == 0] = 1.0
    normals = normals / length[:, None]
    with open(path, "wb") as f:
        f.write(name.encode("ascii")[:80].ljust(80, b" "))
        f.write(struct.pack("<I", len(tris)))
        for nrm, tri in zip(normals, tris):
            f.write(struct.pack("<12fH", *nrm, *tri.reshape(-1), 0))


# --------------------------------------------------------------------------
# Cross-section drawing
# --------------------------------------------------------------------------
def draw_section(path: Path, bore_d: float, ring_bore_d: float) -> None:
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib.patches import Polygon, Rectangle
    except ImportError:
        print("matplotlib is not installed: no cross-section drawing")
        return

    h = cap_height()
    z_disc = LIP_T
    z_shoulder = LIP_T + FILTER_T + POCKET_EXTRA_DEPTH
    z_rim = z_shoulder + RING_T              # front rim of the lens, with the ring installed
    fig, ax = plt.subplots(figsize=(7.5, 6.2), dpi=150)

    cap = np.asarray(cap_profile(bore_d))
    ring = np.asarray(ring_profile(ring_bore_d)) + np.array([0.0, z_shoulder])
    for sign in (1, -1):
        ax.add_patch(Polygon(cap * [sign, 1], closed=True, fc="#2b2b2b", ec="black", lw=0.6,
                             label="Cap" if sign == 1 else None))
        ax.add_patch(Polygon(ring * [sign, 1], closed=True, fc="#c77d1e", ec="black", lw=0.6,
                             label="Retainer ring" if sign == 1 else None))
        # lens barrel (outline only: the inside shape of the lens is not known)
        ax.add_patch(Rectangle((sign * LENS_BARREL_D / 2 - (1.6 if sign == 1 else 0), z_rim), 1.6, h - z_rim + 3.0,
                               fc="#b9c2cc", ec="#5a6470", lw=0.6,
                               label="Lens barrel (outline)" if sign == 1 else None))
    ax.add_patch(Rectangle((-FILTER_D / 2, z_disc), FILTER_D, FILTER_T, fc="#6aa7e8", ec="#1f4f8a", lw=0.6,
                           label=f"Filter disc {FILTER_D:g} x {FILTER_T:g}"))

    def dim(d, z, text, dz=0.0):
        ax.annotate("", xy=(-d / 2, z), xytext=(d / 2, z),
                    arrowprops=dict(arrowstyle="<->", lw=0.7, color="#a01010"))
        ax.text(0, z - 0.12 + dz, text, ha="center", va="bottom", fontsize=8, color="#a01010")

    dim(OPENING_D, -0.9, f"opening Ø{OPENING_D:.1f}")
    dim(FILTER_D + POCKET_CLEARANCE_D, z_disc + FILTER_T / 2 - 0.25, f"pocket Ø{FILTER_D + POCKET_CLEARANCE_D:.1f}")
    dim(bore_d, h - 1.6, f"bore Ø{bore_d:.1f}")
    dim(bore_d + 2 * WALL, h + 3.6, f"outside Ø{bore_d + 2 * WALL:.1f}")
    r_out = bore_d / 2 + WALL
    ax.annotate("", xy=(r_out + 1.2, 0), xytext=(r_out + 1.2, h),
                arrowprops=dict(arrowstyle="<->", lw=0.7, color="#a01010"))
    ax.text(r_out + 1.45, h / 2, f"{h:.2f}", rotation=90, va="center", fontsize=8, color="#a01010")

    ax.text(0, -2.0, "FRONT (to the ball). This face is on the print bed.", ha="center", fontsize=8)
    ax.text(0, h + 5.0, "CAMERA", ha="center", fontsize=8)
    ax.axvline(0, color="#888888", lw=0.5, ls="-.")
    ax.set_xlim(-r_out - 3.2, r_out + 3.2)
    ax.set_ylim(h + 5.8, -2.8)               # front at the bottom, as printed
    ax.set_aspect("equal")
    ax.set_xlabel("mm")
    ax.set_ylabel("mm from the front face")
    ax.set_title(f"FlopShot filter cap, bore {bore_d:.1f} mm: cross-section", fontsize=10)
    ax.legend(loc="center", bbox_to_anchor=(0.5, 0.36), fontsize=7, framealpha=0.9)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


# --------------------------------------------------------------------------
def main() -> None:
    h = cap_height()
    print(f"cap height {h:.2f} mm, opening {OPENING_D:.1f} mm, pocket {FILTER_D + POCKET_CLEARANCE_D:.1f} mm")
    default_bore = None
    for clearance in FIT_CLEARANCES:
        bore = round(LENS_BARREL_D + clearance, 2)
        tris = revolve(cap_profile(bore))
        path = OUT_DIR / f"filter-cap-bore-{bore:.1f}.stl"
        write_stl(path, tris, f"FlopShot filter cap bore {bore:.1f}")
        print(f"{path.name}: bore {bore:.1f}, outside {bore + 2 * WALL:.1f}, "
              f"{len(tris)} triangles, volume {signed_volume(tris) / 1000:.2f} cm3")
        if abs(clearance - 0.2) < 1e-9:
            default_bore = bore
    if default_bore is None:
        default_bore = round(LENS_BARREL_D + FIT_CLEARANCES[len(FIT_CLEARANCES) // 2], 2)
    # One ring for all caps: made for the smallest bore so that it goes into each cap.
    ring_bore = round(LENS_BARREL_D + min(FIT_CLEARANCES), 2)
    tris = revolve(ring_profile(ring_bore))
    path = OUT_DIR / "filter-retainer-ring.stl"
    write_stl(path, tris, "FlopShot filter retainer ring")
    print(f"{path.name}: {RING_ID:.1f} x {ring_bore - RING_OD_CLEARANCE:.1f} x {RING_T:.1f}, {len(tris)} triangles")
    draw_section(OUT_DIR / "filter-cap-section.png", default_bore, ring_bore)


if __name__ == "__main__":
    main()
