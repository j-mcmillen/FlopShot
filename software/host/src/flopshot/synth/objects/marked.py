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
"""

from __future__ import annotations

from dataclasses import dataclass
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

PatternKind = Literal["dots", "line", "logo"]
PATTERN_KINDS: tuple[PatternKind, ...] = ("dots", "line", "logo")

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

    def __post_init__(self) -> None:
        if self.kind not in PATTERN_KINDS:
            raise ValueError(f"the pattern must be one of {', '.join(PATTERN_KINDS)}")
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
        d: dict[str, Any] = {
            "kind": self.kind,
            "size_m": float(self.size_m),
            "mark_albedo": float(self.mark_albedo),
        }
        if self.kind == "dots":
            d["dot_directions_ball"] = [vec(v) for v in DOT_DIRECTIONS]
        return d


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
