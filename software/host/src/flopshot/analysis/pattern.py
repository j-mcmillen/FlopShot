"""The marking pattern of a marked ball (vision-design.md section 8.7.1; Vision 8, issue #103).

The pattern is data, not code. A pattern file gives the marks on the ball in the ball frame:

- ``dots``: round dots. The format of ``hardware/ball-marking-jig/dot-pattern-a1.json``:
  ``dot_diameter_mm`` gives the diameter of each size, each dot has ``unit`` (the direction of
  its centre, a unit vector of the ball frame) and ``size``. The radius of a dot is half its
  diameter, as an arc length on the surface.
- ``bands`` (optional): bands on great circles. Each band has ``normal`` (the unit normal of
  the plane of its great circle) and ``width_mm`` (the full width, as an arc length).

The orientation step (``flopshot.analysis.orientation``) uses the pattern only through
``MarkPattern.marked``: a direction of the ball frame is on a mark or not. Thus a different
pattern file needs no change of the method.

The pattern of the analysis is ``PATTERN_NAME`` (``a1``, the recommendation of
``ball-marking-pattern.md``; owner decision of 17 December 2026, provisional until the infrared
examination of issue #134). The package has a copy of the file of the jig
(``patterns/dot-pattern-a1.json``; a test makes sure that the files are equal). The analysis
uses the NOMINAL positions of the dots: the real dots of a ball are not measured (owner
decision of 17 December 2026).

``mark_field`` gives the pattern blurred on the sphere (the share of a small cap that is on a
mark) as a table of a cube map. The orientation step compares this prediction with the image.
"""

from __future__ import annotations

import functools
import json
import math
from collections.abc import Sequence
from dataclasses import dataclass
from importlib import resources

import cv2
import numpy as np

from flopshot.analysis.types import BALL_RADIUS_M

#: The pattern of the marked balls (``labels.ball`` ``marked`` or ``radar-marked``).
PATTERN_NAME = "a1"
#: The files of the patterns in the package folder ``patterns``.
PATTERN_FILES = {"a1": "dot-pattern-a1.json"}
#: A direction of a pattern file must have a length of 1 within this tolerance.
UNIT_TOLERANCE = 1e-3


@dataclass(frozen=True, slots=True)
class MarkPattern:
    """The marks of a ball in the ball frame. ``dot_directions``: the unit vector of the centre
    of each dot (N, 3); ``dot_radii_m``: the radius of each dot (an arc length on the surface).
    ``band_normals`` and ``band_half_widths_m``: the bands on great circles."""

    name: str
    dot_directions: tuple[tuple[float, float, float], ...] = ()
    dot_radii_m: tuple[float, ...] = ()
    band_normals: tuple[tuple[float, float, float], ...] = ()
    band_half_widths_m: tuple[float, ...] = ()

    def __post_init__(self) -> None:
        if len(self.dot_directions) != len(self.dot_radii_m):
            raise ValueError("a pattern needs one radius for each dot")
        if len(self.band_normals) != len(self.band_half_widths_m):
            raise ValueError("a pattern needs one width for each band")
        if not self.dot_directions and not self.band_normals:
            raise ValueError("a pattern needs one mark or more")
        for rows in (self.dot_directions, self.band_normals):
            if rows:
                d = np.asarray(rows, dtype=np.float64)
                if d.ndim != 2 or d.shape[1] != 3 or not np.all(np.isfinite(d)):
                    raise ValueError("a direction of a pattern needs 3 finite values")
                if np.any(np.abs(np.linalg.norm(d, axis=1) - 1.0) > UNIT_TOLERANCE):
                    raise ValueError("a direction of a pattern must be a unit vector")
        for sizes in (self.dot_radii_m, self.band_half_widths_m):
            s = np.asarray(sizes, dtype=np.float64)
            if s.size and (not np.all(np.isfinite(s)) or np.any(s <= 0) or np.any(s >= 0.02)):
                raise ValueError("the size of a mark must be more than 0 and less than 20 mm")

    def _unit(self, rows: Sequence[Sequence[float]]) -> np.ndarray:
        d = np.asarray(rows, dtype=np.float64).reshape(-1, 3)
        return d / np.linalg.norm(d, axis=1)[:, None]

    def marked(self, n_ball: np.ndarray, radius_m: float = BALL_RADIUS_M) -> np.ndarray:
        """True for the unit directions ``n_ball`` (N, 3) of the ball frame that are on a mark."""
        n = np.asarray(n_ball, dtype=np.float64).reshape(-1, 3)
        out = np.zeros(n.shape[0], dtype=bool)
        if self.dot_directions:
            cos_max = np.cos(np.asarray(self.dot_radii_m) / radius_m)
            out |= np.any(n @ self._unit(self.dot_directions).T >= cos_max, axis=1)
        if self.band_normals:
            sin_max = np.sin(np.asarray(self.band_half_widths_m) / radius_m)
            out |= np.any(np.abs(n @ self._unit(self.band_normals).T) <= sin_max, axis=1)
        return out

    def mark_count(self) -> int:
        return len(self.dot_directions) + len(self.band_normals)


def pattern_from_json(text: str, name: str) -> MarkPattern:
    """A ``MarkPattern`` from the text of a pattern file (see the module text)."""
    data = json.loads(text)
    dirs: list[tuple[float, float, float]] = []
    radii: list[float] = []
    if "dots" in data:
        sizes = {k: float(v) for k, v in data["dot_diameter_mm"].items()}
        for dot in data["dots"]:
            u = np.asarray(dot["unit"], dtype=np.float64)
            u = u / np.linalg.norm(u)
            dirs.append((float(u[0]), float(u[1]), float(u[2])))
            radii.append(sizes[dot["size"]] / 2000.0)
    normals: list[tuple[float, float, float]] = []
    widths: list[float] = []
    for band in data.get("bands", ()):
        u = np.asarray(band["normal"], dtype=np.float64)
        u = u / np.linalg.norm(u)
        normals.append((float(u[0]), float(u[1]), float(u[2])))
        widths.append(float(band["width_mm"]) / 2000.0)
    return MarkPattern(name, tuple(dirs), tuple(radii), tuple(normals), tuple(widths))


@functools.cache
def load_pattern(name: str = PATTERN_NAME) -> MarkPattern:
    """The pattern ``name`` of ``PATTERN_FILES`` from the package. ``KeyError`` for an unknown
    name."""
    file = PATTERN_FILES[name]
    text = resources.files(__package__).joinpath("patterns", file).read_text(encoding="utf-8")
    return pattern_from_json(text, name)


# ---------------------------------------------------------------- the mark field

_OTHER = ((1, 2), (0, 2), (0, 1))
#: The cells of padding around the octahedral table (for the bilinear lookup at its border).
_PAD = 2


@dataclass(frozen=True, slots=True, eq=False)
class MarkField:
    """The share of a small cap that is on a mark, in two tables of the ball frame (one for
    each half of the ball, ``z >= 0`` and ``z < 0``), one above the other in ``table``.

    A unit direction ``(x, y, z)`` maps to ``(u, v) = (x, y) / (|x| + |y| + |z|)`` in the table
    of its half: ``m`` x ``m`` cells for ``u`` (columns) and ``v`` (rows) from -1 to 1, and
    ``_PAD`` cells of padding on each side. A cell of the half ``z >= 0`` with ``|u| + |v| <= 1``
    is the direction ``(u, v, 1 - |u| - |v|)`` (normalised); outside that square the same
    formula gives a direction of the other half: thus the table continues across the edge of
    its half, and the bilinear lookup (``cv2.remap``) needs no special case there. The half
    ``z < 0`` is the same with ``-(1 - |u| - |v|)``."""

    table: np.ndarray  # (2 (m + 2 _PAD), m + 2 _PAD) float32
    sigma_deg: float

    @property
    def cells(self) -> int:
        return int(self.table.shape[1]) - 2 * _PAD

    def lookup_xyz(self, x: np.ndarray, y: np.ndarray, z: np.ndarray) -> np.ndarray:
        """The field at the unit directions with the components ``x``, ``y``, ``z`` (float32
        arrays of one 2-D shape, each dimension less than 32767). The result has that shape."""
        half = np.float32(0.5 * self.cells)
        inv = half / (np.abs(x) + np.abs(y) + np.abs(z))
        off = np.float32(half - 0.5 + _PAD)
        mu = x * inv
        mu += off
        mv = y * inv
        mv += off
        mv += (z < 0) * np.float32(self.table.shape[1])
        return cv2.remap(self.table, mu, mv, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)

    def lookup(self, d: np.ndarray) -> np.ndarray:
        """The field at unit directions ``d`` (..., 3) of the ball frame."""
        d = np.asarray(d, dtype=np.float32)
        shape = d.shape[:-1]
        flat = d.reshape(-1, 3)
        k = flat.shape[0]
        cols = 4096
        rows = max(1, (k + cols - 1) // cols)
        pad = np.zeros((rows * cols, 3), dtype=np.float32)
        pad[:, 2] = 1.0
        pad[:k] = flat
        out = self.lookup_xyz(
            np.ascontiguousarray(pad[:, 0].reshape(rows, cols)),
            np.ascontiguousarray(pad[:, 1].reshape(rows, cols)),
            np.ascontiguousarray(pad[:, 2].reshape(rows, cols)),
        )
        return out.reshape(-1)[:k].reshape(shape)


def _face_directions(axis: int, sign: float, coords: np.ndarray) -> np.ndarray:
    """The unit directions (m, m, 3) of the grid ``coords`` x ``coords`` of one face of a cube
    map (the coordinates can be outside -1 to 1: the extended face)."""
    uu, vv = np.meshgrid(coords, coords, indexing="ij")
    d = np.empty((*uu.shape, 3))
    d[..., axis] = sign
    d[..., _OTHER[axis][0]] = uu
    d[..., _OTHER[axis][1]] = vv
    return d / np.linalg.norm(d, axis=-1, keepdims=True)


def _cube_tables(pattern: MarkPattern, sigma_deg: float, radius_m: float) -> np.ndarray:
    """The blurred field in a cube map (6, n, n): for each face, ``pattern.marked`` on a fine
    grid of the face extended by 3 sigma on each side (thus the blur does not stop at the edge
    of a face), a Gaussian blur, and an area average to the cells."""
    cell_deg = max(0.25, sigma_deg / 4.0)
    n = int(math.ceil(2.0 / math.tan(math.radians(cell_deg))))
    sub = max(1, int(math.ceil(cell_deg / 0.5 - 1e-9)))
    nf = n * sub
    step = 2.0 / nf
    sigma_cells = math.radians(sigma_deg) / step
    margin = int(math.ceil(3.0 * sigma_cells)) + 1
    coords = -1.0 + (np.arange(-margin, nf + margin) + 0.5) * step
    table = np.empty((6, n, n), dtype=np.float32)
    for a in range(3):
        for s in (0, 1):
            d = _face_directions(a, 1.0 if s == 0 else -1.0, coords)
            img = pattern.marked(d.reshape(-1, 3), radius_m).reshape(d.shape[:2]).astype(np.float32)
            if sigma_cells > 0.3:
                img = cv2.GaussianBlur(img, (0, 0), sigma_cells, borderType=cv2.BORDER_REPLICATE)
            img = img[margin : margin + nf, margin : margin + nf]
            if sub > 1:
                img = img.reshape(n, sub, n, sub).mean(axis=(1, 3))
            table[2 * a + s] = img
    return table


def _cube_lookup(table: np.ndarray, d: np.ndarray) -> np.ndarray:
    """The bilinear lookup of a cube map (6, n, n) at unit directions ``d`` (N, 3)."""
    n = table.shape[1]
    x, y, z = d[:, 0], d[:, 1], d[:, 2]
    ax, ay, az = np.abs(x), np.abs(y), np.abs(z)
    is_x = (ax >= ay) & (ax >= az)
    is_y = ~is_x & (ay >= az)
    a = np.where(is_x, 0, np.where(is_y, 1, 2))
    major = np.where(is_x, x, np.where(is_y, y, z))
    face = 2 * a + (major < 0)
    inv = (0.5 * n) / np.abs(major)
    u = np.where(is_x, y, x) * inv
    v = np.where(a == 2, y, z) * inv
    fu = np.clip(u + (0.5 * n - 0.5), 0.0, n - 1.01)
    fv = np.clip(v + (0.5 * n - 0.5), 0.0, n - 1.01)
    i0 = fu.astype(np.int64)
    j0 = fv.astype(np.int64)
    du = fu - i0
    dv = fv - j0
    t = table.reshape(-1)
    base = face * (n * n) + i0 * n + j0
    t00, t01, t10, t11 = t[base], t[base + 1], t[base + n], t[base + n + 1]
    return t00 + dv * (t01 - t00) + du * (t10 - t00 + dv * (t11 - t10 - t01 + t00))


def _half_directions(m: int, sign: float) -> np.ndarray:
    """The unit directions (m + 2 _PAD, m + 2 _PAD, 3) of the cells of the table of one half
    (rows: v, columns: u; see ``MarkField``)."""
    c = -1.0 + (np.arange(-_PAD, m + _PAD) + 0.5) * (2.0 / m)
    u, v = np.meshgrid(c, c, indexing="xy")
    d = np.stack([u, v, sign * (1.0 - np.abs(u) - np.abs(v))], axis=-1)
    return d / np.linalg.norm(d, axis=-1, keepdims=True)


@functools.lru_cache(maxsize=32)
def mark_field(
    pattern: MarkPattern, sigma_deg: float, radius_m: float = BALL_RADIUS_M
) -> MarkField:
    """The mark field of ``pattern`` with a Gaussian blur of ``sigma_deg`` on the sphere
    (cached).

    Method: the blurred field in a cube map (``_cube_tables``: a cell of approximately
    sigma / 4, at least 0.25 degree at the centre of a face; ``pattern.marked`` on a grid of
    0.5 degree or less), then resampled into the two tables of ``MarkField`` (a cell of
    approximately the same angle). The angle of a cell of a cube face is smaller toward the
    edge of the face (to one half), thus the blur in degrees is there smaller too. The
    orientation step does not need an exact blur."""
    cube = _cube_tables(pattern, sigma_deg, radius_m)
    cell_deg = max(0.25, sigma_deg / 4.0)
    m = int(math.ceil(115.0 / cell_deg))
    parts = []
    for sign in (1.0, -1.0):
        d = _half_directions(m, sign)
        parts.append(_cube_lookup(cube, d.reshape(-1, 3)).reshape(d.shape[:2]))
    table = np.concatenate(parts, axis=0).astype(np.float32)
    return MarkField(np.ascontiguousarray(table), float(sigma_deg))


__all__ = [
    "PATTERN_FILES",
    "PATTERN_NAME",
    "MarkField",
    "MarkPattern",
    "load_pattern",
    "mark_field",
    "pattern_from_json",
]
