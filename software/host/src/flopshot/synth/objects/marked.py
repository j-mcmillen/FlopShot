"""A ball with a pattern (a marked ball for the measured spin, Vision 8) and its rotation
between the flashes (task V2-T3, issue #71).

The pattern is an albedo function on the surface of the ball, in the ball frame (a frame that
turns with the ball). The orientation of the ball is ``R_unit_ball``: ``p_unit = R_unit_ball
@ p_ball`` (the direction of vision-frames.md section 3). Before the launch the ball is at rest
with ``R0_unit_ball``. After the launch it turns with the spin vector of the shot:

    R_unit_ball(t) = Rot(omega_unit, |omega_unit| x tau) @ R0_unit_ball,  tau = t - launch_us

``omega_unit = R_unit_fixture @ ShotSpec.omega_target_radps()`` (vision-frames.md sections 7
and 8.3; the target frame has the axes of the fixture frame). The rotation from one flash to
the next is ``Rot(omega_unit, |omega_unit| x dt)``, as vision-design.md section 8.7.1 step 3
uses it. The flight does not depend on the spin (``flopshot.synth.flight``).

Patterns (first values, not the design of task V8-T1):

- ``"dots"``: round dots at fixed directions of the ball frame (not symmetric).
- ``"line"``: a band on the great circle perpendicular to the ball +Z axis.
- ``"logo"``: a patch like a printed logo: a rectangle on the ball +X side, and a smaller
  rectangle above it on one side (not symmetric).
- ``"dotset"``: round dots from a ``DotSet``: a direction and a radius for each dot (issue
  #102). ``dotset_a1`` gives the dot pattern A1 of the ball marking jig
  (``hardware/ball-marking-jig/dot-pattern-a1.json``; the package has a copy of that file).

``candidate_names`` and ``candidate_pattern`` give the candidate patterns of issue #102 (task
V8-T1): A1, variants of A1 and the patterns of the first values as reference rows.
"""

from __future__ import annotations

import functools
import json
from collections.abc import Sequence
from dataclasses import dataclass
from importlib import resources
from pathlib import Path
from typing import Any, Literal

import numpy as np

from flopshot.storage.fields import FLASH_KEY
from flopshot.synth.camera import Cam, StereoRig
from flopshot.synth.constants import BALL_RADIUS_M
from flopshot.synth.flight import BallFlight, ShotSpec
from flopshot.synth.geometry import SessionGeometry
from flopshot.synth.objects.common import mat, vec
from flopshot.synth.objects.shapes import rotation
from flopshot.synth.projection import outline_points
from flopshot.synth.scene import Hit, Rect, rect_from_points, sphere_hit
from flopshot.synth.shot import ShotTruth

PatternKind = Literal["dots", "line", "logo", "dotset"]
PATTERN_KINDS: tuple[PatternKind, ...] = ("dots", "line", "logo", "dotset")

#: The directions of the dots in the ball frame (unit vectors, not symmetric).
DOT_DIRECTIONS = np.array(
    [
        [1.0, 0.0, 0.0],
        [0.0, 1.0, 0.0],
        [0.0, 0.0, 1.0],
        [-0.6, -0.6, 0.53],
        [0.3, -0.8, -0.52],
        [-0.7, 0.2, -0.68],
    ]
)
DOT_DIRECTIONS = DOT_DIRECTIONS / np.linalg.norm(DOT_DIRECTIONS, axis=1)[:, None]

#: The file of pattern A1 in the package: a copy of
#: ``hardware/ball-marking-jig/dot-pattern-a1.json`` (a test makes sure that the files are equal).
A1_FILE = "dot-pattern-a1.json"
#: A direction of a ``DotSet`` must have a length of 1 within this tolerance.
UNIT_TOLERANCE = 1e-3


@dataclass(frozen=True, slots=True)
class DotSet:
    """Round dots on the ball. ``directions_ball``: the unit vector of the centre of each dot,
    in the ball frame. ``radii_m``: the radius of each dot, as an arc length on the surface."""

    name: str
    directions_ball: tuple[tuple[float, float, float], ...]
    radii_m: tuple[float, ...]

    def __post_init__(self) -> None:
        d = np.asarray(self.directions_ball, dtype=np.float64)
        r = np.asarray(self.radii_m, dtype=np.float64)
        if d.ndim != 2 or d.shape[0] == 0 or d.shape[1] != 3:
            raise ValueError("a dot set must have one or more directions of 3 values")
        if r.shape != (d.shape[0],):
            raise ValueError("a dot set must have one radius for each direction")
        if not np.all(np.isfinite(d)) or np.any(
            np.abs(np.linalg.norm(d, axis=1) - 1.0) > UNIT_TOLERANCE
        ):
            raise ValueError("the directions of a dot set must be unit vectors")
        if not np.all(np.isfinite(r)) or np.any(r <= 0.0) or np.any(r >= BALL_RADIUS_M):
            raise ValueError("the radius of a dot must be more than 0 and less than R")

    def directions(self) -> np.ndarray:
        """The directions (N, 3), each with a length of exactly 1."""
        d = np.asarray(self.directions_ball, dtype=np.float64)
        return d / np.linalg.norm(d, axis=1)[:, None]

    def radii(self) -> np.ndarray:
        return np.asarray(self.radii_m, dtype=np.float64)

    def scaled(self, factor: float, name: str) -> DotSet:
        """The same dots with each radius times ``factor``."""
        return self.with_radii([r * factor for r in self.radii_m], name)

    def with_radii(self, radii_m: Sequence[float], name: str) -> DotSet:
        """The same directions with new radii."""
        return DotSet(name, self.directions_ball, tuple(float(r) for r in radii_m))

    def subset(self, indices: Sequence[int], name: str) -> DotSet:
        """Some dots only (indices from 0, in this sequence)."""
        idx = [int(i) for i in indices]
        return DotSet(
            name,
            tuple(self.directions_ball[i] for i in idx),
            tuple(self.radii_m[i] for i in idx),
        )

    def json(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "dot_directions_ball": [vec(v) for v in self.directions_ball],
            "dot_radii_m": [float(r) for r in self.radii_m],
        }


def _dotset_from_text(text: str, name: str | None) -> DotSet:
    """A ``DotSet`` from the JSON format of ``dot-pattern-a1.json``: ``dot_diameter_mm`` gives
    the diameter of each size, and each dot has ``unit`` and ``size``. The radius of a dot is
    half its diameter (an arc length on the surface)."""
    data = json.loads(text)
    sizes = {k: float(v) for k, v in data["dot_diameter_mm"].items()}
    dirs = []
    radii = []
    for dot in data["dots"]:
        u = np.asarray(dot["unit"], dtype=np.float64)
        dirs.append(vec(u / np.linalg.norm(u)))
        radii.append(sizes[dot["size"]] / 2000.0)
    return DotSet(name if name is not None else str(data["name"]), tuple(dirs), tuple(radii))


def load_dotset(path: str | Path, name: str | None = None) -> DotSet:
    """Read a dot pattern file (the JSON format of ``dot-pattern-a1.json``). ``name``: the
    name of the dot set (None: the ``name`` of the file)."""
    return _dotset_from_text(Path(path).read_text(encoding="utf-8"), name)


@functools.cache
def dotset_a1() -> DotSet:
    """Pattern A1 of the ball marking jig (24 dots: 18 of 3.5 mm and 6 of 5.5 mm), from the
    copy of the file in the package. The name is ``"a1"``."""
    text = resources.files(__package__).joinpath(A1_FILE).read_text(encoding="utf-8")
    return _dotset_from_text(text, "a1")


@dataclass(frozen=True, slots=True)
class BallPattern:
    """The pattern of a marked ball. ``size_m``: the radius of a dot, the half width of the
    line, or the half height of the logo (on the surface). ``mark_albedo``: the albedo of the
    marks (the ink at 850 nm). ``R0_unit_ball``: the orientation at rest (None: the identity).
    """

    kind: PatternKind = "dots"
    size_m: float = 0.004
    mark_albedo: float = 0.08
    R0_unit_ball: tuple[tuple[float, float, float], ...] | None = None
    dotset: DotSet | None = None

    def __post_init__(self) -> None:
        if self.kind not in PATTERN_KINDS:
            raise ValueError(f"the pattern must be one of {', '.join(PATTERN_KINDS)}")
        if (self.kind == "dotset") != (self.dotset is not None):
            raise ValueError('the kind "dotset" needs a dot set, and only that kind has one')
        if not 0.0 < self.size_m < BALL_RADIUS_M:
            raise ValueError("the size of the marks must be more than 0 and less than R")

    def r0(self) -> np.ndarray:
        if self.R0_unit_ball is None:
            return np.eye(3)
        r = np.asarray(self.R0_unit_ball, dtype=np.float64).reshape(3, 3)
        if not np.allclose(r.T @ r, np.eye(3), atol=1e-9) or np.linalg.det(r) < 0:
            raise ValueError("R0_unit_ball must be a rotation matrix")
        return r

    def marked(self, n_ball: np.ndarray, radius_m: float) -> np.ndarray:
        """True for the unit directions ``n_ball`` (N, 3) of the ball frame on a mark."""
        if self.dotset is not None:
            # One comparison for all dots: the cosine of the angular radius of each dot.
            cos_max = np.cos(self.dotset.radii() / radius_m)
            return np.any(n_ball @ self.dotset.directions().T >= cos_max, axis=1)
        s = self.size_m / radius_m  # angle on the surface (radians)
        if self.kind == "dots":
            cos_max = np.cos(s)
            return np.any(n_ball @ DOT_DIRECTIONS.T >= cos_max, axis=1)
        if self.kind == "line":
            return np.abs(n_ball[:, 2]) <= np.sin(s)
        # Logo: a rectangle 3 s wide and 2 s high on +X, and a small square above one end.
        x, y, z = n_ball[:, 0], n_ball[:, 1], n_ball[:, 2]
        front = x > 0.0
        main = front & (np.abs(y) <= np.sin(3.0 * s)) & (np.abs(z) <= np.sin(s))
        mark = front & (y >= np.sin(1.5 * s)) & (y <= np.sin(3.0 * s))
        mark &= (z > np.sin(1.4 * s)) & (z <= np.sin(2.6 * s))
        return main | mark

    def json(self) -> dict[str, Any]:
        if self.dotset is not None:
            return {"kind": self.kind, "mark_albedo": float(self.mark_albedo)} | (
                self.dotset.json()
            )
        d: dict[str, Any] = {
            "kind": self.kind,
            "size_m": float(self.size_m),
            "mark_albedo": float(self.mark_albedo),
        }
        if self.kind == "dots":
            d["dot_directions_ball"] = [vec(v) for v in DOT_DIRECTIONS]
        return d


# --------------------------------------------------------------------------- candidates (#102)

#: The diameters (mm) of the small and the large dots of the variants of A1 that change only
#: the sizes: name -> (small, large).
A1_SIZE_VARIANTS: dict[str, tuple[float, float]] = {
    "a1-big": (4.5, 7.0),
    "a1-small": (2.5, 4.0),
    "a1-equal": (4.5, 4.5),
}
#: The 6 small dots of ``a1-12`` (dot numbers of the jig README, from 1). Rule: of all the
#: 18564 selections of 6 of the 18 small dots (with the 6 large dots), the selection with
#: (1) the largest smallest count of dots within 55 degrees of the view axis, then (2) the
#: smallest number of view directions with that count, then (3) the largest smallest angle
#: between two dots. 4000 view directions on a Fibonacci sphere: smallest count 1 (in 74 of
#: the 4000 directions), mean count 2.56. Full A1: smallest 2, mean 5.12. The 6 large dots
#: only: smallest 0, mean 1.28.
A1_12_SMALL_DOTS = (1, 14, 17, 18, 20, 22)
#: The candidate patterns of issue #102, in the sequence of the study.
CANDIDATE_NAMES = (
    "a1",
    "a1-big",
    "a1-small",
    "a1-equal",
    "a1-12",
    "a1-6large",
    "ref-dots6",
    "ref-line",
    "ref-logo",
)


def candidate_names() -> tuple[str, ...]:
    """The names of the candidate patterns of issue #102."""
    return CANDIDATE_NAMES


def _large_dots(a1: DotSet) -> list[int]:
    """The indices of the large dots of A1 (the dots with the largest radius)."""
    r = a1.radii()
    return [int(i) for i in np.flatnonzero(r >= r.max() - 1e-9)]


def candidate_dotset(name: str) -> DotSet:
    """The dot set of a candidate of the kind ``"dotset"`` (``a1...``)."""
    a1 = dotset_a1()
    large = set(_large_dots(a1))
    if name == "a1":
        return a1
    if name in A1_SIZE_VARIANTS:
        small_mm, large_mm = A1_SIZE_VARIANTS[name]
        radii = [(large_mm if i in large else small_mm) / 2000.0 for i in range(len(a1.radii_m))]
        return a1.with_radii(radii, name)
    if name == "a1-12":
        return a1.subset(sorted(large) + [i - 1 for i in A1_12_SMALL_DOTS], name)
    if name == "a1-6large":
        return a1.subset(sorted(large), name)
    raise ValueError(f"no dot set for the candidate {name!r}")


def candidate_pattern(name: str, mark_albedo: float = 0.08) -> BallPattern:
    """The pattern of a candidate of ``candidate_names``. The ``ref-...`` names give the kinds
    ``"dots"``, ``"line"`` and ``"logo"`` with their default size."""
    if name not in CANDIDATE_NAMES:
        raise ValueError(f"the candidate must be one of {', '.join(CANDIDATE_NAMES)}")
    if name.startswith("ref-"):
        kind = {"ref-dots6": "dots", "ref-line": "line", "ref-logo": "logo"}[name]
        return BallPattern(kind, mark_albedo=mark_albedo)  # type: ignore[arg-type]
    return BallPattern("dotset", mark_albedo=mark_albedo, dotset=candidate_dotset(name))


@dataclass(frozen=True, slots=True, eq=False)
class MarkedBall:
    """The ball of the shot with a pattern. It replaces ``flopshot.synth.scene.Ball``
    (``build_scene(ball=...)``). Same flight, same light; the albedo comes from the pattern."""

    flight: BallFlight
    pattern: BallPattern
    omega_unit_radps: np.ndarray
    radius_m: float = BALL_RADIUS_M
    albedo: float = 0.90
    name: str = "marked_ball"
    static: bool = False

    def orientation(self, t_us: np.ndarray | float) -> np.ndarray:
        """``R_unit_ball`` at the times: (3, 3) for one time, else (N, 3, 3)."""
        t = np.asarray(t_us, dtype=np.float64)
        tau = np.maximum(t - self.flight.launch_us, 0.0) * 1e-6
        w = np.asarray(self.omega_unit_radps, dtype=np.float64)
        rot = rotation(w, float(np.linalg.norm(w)) * tau)
        return rot @ self.pattern.r0()

    def moves(self, t0_us: float, t1_us: float) -> bool:
        return t1_us > self.flight.launch_us

    def bounds(self, rig: StereoRig, cam: Cam, t0_us: float, t1_us: float) -> Rect | None:
        times = np.array([t0_us, 0.5 * (t0_us + t1_us), t1_us])
        centres = rig.to_cam(cam, self.flight.position_unit(times))
        if np.any(centres[:, 2] <= self.radius_m * 1.5):
            return None
        pts = np.concatenate(
            [outline_points(rig.model(cam), c, self.radius_m, 32) for c in centres]
        )
        return rect_from_points(rig, cam, pts, pad_px=3)

    def intersect(self, origin: np.ndarray, dirs: np.ndarray, t_us: np.ndarray) -> Hit:
        uniq, inv = np.unique(np.asarray(t_us, dtype=np.float64), return_inverse=True)
        centres = self.flight.position_unit(uniq)
        dist, normal = sphere_hit(
            origin, dirs, centres[:1] if uniq.size == 1 else centres[inv], self.radius_m
        )
        hit = np.isfinite(dist)
        albedo = np.zeros(dirs.shape[0])
        if np.any(hit):
            rot = self.orientation(uniq)
            if uniq.size == 1:
                n_ball = normal[hit] @ rot[0] if rot.ndim == 3 else normal[hit] @ rot
            else:
                n_ball = np.einsum("nji,nj->ni", rot[inv[hit]], normal[hit])
            marks = self.pattern.marked(n_ball, self.radius_m)
            albedo[hit] = np.where(marks, self.pattern.mark_albedo, self.albedo)
        return Hit(dist, normal, albedo)


def make_marked_ball(shot: ShotSpec, geometry: SessionGeometry, pattern: BallPattern) -> MarkedBall:
    return MarkedBall(
        shot.flight(geometry),
        pattern,
        geometry.dir_to_unit(shot.omega_target_radps()),
        radius_m=shot.ball_radius_m,
    )


def marked_ball_truth(ball: MarkedBall, truth: ShotTruth) -> dict[str, Any]:
    """The truth of a marked ball (shot record format section 13: ``objects.marked_ball``):
    the pattern, the spin vector in the unit frame and ``R_unit_ball`` at each flash."""
    return {
        "pattern": ball.pattern.json(),
        "omega_unit_radps": vec(ball.omega_unit_radps),
        "R0_unit_ball": mat(ball.pattern.r0()),
        "flashes": [
            {
                FLASH_KEY: int(f.flash.flash),
                "t_us": float(f.flash.t_us),
                "R_unit_ball": mat(ball.orientation(float(f.flash.t_us))),
            }
            for f in truth.flashes
        ],
    }
