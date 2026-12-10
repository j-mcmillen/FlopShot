"""The scene: a list of objects behind one small interface, and the strobe.

Object interface (``SceneObject``). An object gives:

- ``name``: a short text for the debug output.
- ``static``: ``True`` if the object has the same position for the full exposure of the frame
  (the mat, the tee, a background). The renderer draws a static object one time and multiplies
  its light by the energy of all the flashes (vision-design.md section 5, fact 1).
- ``moves(t0_us, t1_us)``: ``True`` if the object moves in this time (then the renderer uses
  more than one time sample: motion blur).
- ``bounds(rig, cam, t0_us, t1_us)``: a pixel rectangle that contains the full image of the
  object for each time in ``[t0_us, t1_us]``, or ``None`` if the object is not in the image.
  The renderer sends rays to the object only in this rectangle. A wrong (too small) rectangle
  cuts the image of the object.
- Optional: ``bounds_pieces(rig, cam, t0_us, t1_us)``: smaller rectangles whose union contains
  the image of the object (for a long thin object across the image). The renderer then casts
  only their union (``render.Renderer.render_electrons``). ``bounds`` must still contain them.
- ``intersect(origin, dirs, t_us)``: the first intersection of each ray with the object at the
  time of the ray. ``origin`` (3,) is the optical centre of the camera in the unit frame,
  ``dirs`` (N, 3) are unit vectors in the unit frame, ``t_us`` (N,) are controller times. It
  gives a ``Hit``: the distance along the ray (``inf`` for no hit), the surface normal (unit
  frame) and the albedo (0 to 1) at the hit point. A pattern on the object (a marked ball, a
  calibration target) is a change of the albedo at the hit point.

Occlusion: the renderer keeps, for each ray, the hit with the smallest distance of all the
objects. Thus the order of the objects in the list does not matter.

Light: one strobe, a point source at ``Strobe.position_unit_m``. A surface point gets
``albedo x max(0, n . l) x (ref_distance_m / d)^2 x e_per_us_at_ref`` electrons for each
microsecond of flash (Lambert, inverse square). ``d`` is the distance from the strobe. Thus a
ball at 0.7 m gets ``(0.5 / 0.7)^2 = 0.51`` of the light of a ball at 0.5 m (vision-design.md
section 5). There are no cast shadows and no other light: the cameras see only the strobe
light (vision-plan.md section 4.1).

To add an object (task V2-T3: club head, legs and shoes, marked ball, calibration fixture,
flat target, background), write a class with these members and put it in ``Scene.objects``.
The renderer core does not change.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable

import numpy as np

from flopshot.synth.camera import Cam, StereoRig
from flopshot.synth.constants import BALL_RADIUS_M
from flopshot.synth.flight import BallFlight
from flopshot.synth.geometry import SessionGeometry
from flopshot.synth.projection import outline_points

Rect = tuple[int, int, int, int]
"""Pixel rectangle ``(x0, y0, x1, y1)``: columns ``x0 .. x1 - 1``, rows ``y0 .. y1 - 1``."""


@dataclass(frozen=True, slots=True, eq=False)
class Hit:
    """The result of ``SceneObject.intersect`` for N rays."""

    dist_m: np.ndarray
    normal_unit: np.ndarray
    albedo: np.ndarray

    @staticmethod
    def miss(n: int) -> Hit:
        return Hit(np.full(n, np.inf), np.zeros((n, 3)), np.zeros(n))


@runtime_checkable
class SceneObject(Protocol):
    name: str
    static: bool

    def moves(self, t0_us: float, t1_us: float) -> bool: ...

    def bounds(self, rig: StereoRig, cam: Cam, t0_us: float, t1_us: float) -> Rect | None: ...

    def intersect(self, origin: np.ndarray, dirs: np.ndarray, t_us: np.ndarray) -> Hit: ...


@dataclass(frozen=True, slots=True, eq=False)
class Strobe:
    """The strobe: a point source in the unit frame.

    The position of the strobe is not designed. The default is 0.10 m from camera A, away
    from camera B, and 0.08 m above it (decision for the owner). ``e_per_us_at_ref``: electrons
    in a pixel that sees a white surface (albedo 1) perpendicular to the strobe at
    ``ref_distance_m``, for each microsecond of flash. The default gives approximately
    150 grey levels for the brightest point of one moving ball image at 0.6 m with a 12 us flash
    and the default sensor.
    """

    position_unit_m: np.ndarray = field(default_factory=lambda: np.array([-0.10, -0.08, 0.0]))
    e_per_us_at_ref: float = 700.0
    ref_distance_m: float = 0.5

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "position_unit_m", np.asarray(self.position_unit_m, dtype=np.float64)
        )


@dataclass(frozen=True, slots=True, eq=False)
class Scene:
    objects: tuple[SceneObject, ...]
    strobe: Strobe = field(default_factory=Strobe)


# ----------------------------------------------------------------- helpers for objects


def rect_from_points(rig: StereoRig, cam: Cam, pts_px: np.ndarray, pad_px: int = 2) -> Rect | None:
    """The pixel rectangle around image points, with ``pad_px``, cut to the image."""
    m = rig.model(cam)
    if pts_px.size == 0 or not np.all(np.isfinite(pts_px)):
        return (0, 0, m.width_px, m.height_px)
    x0 = max(0, math.floor(float(pts_px[:, 0].min()) + 0.5) - pad_px)
    y0 = max(0, math.floor(float(pts_px[:, 1].min()) + 0.5) - pad_px)
    x1 = min(m.width_px, math.floor(float(pts_px[:, 0].max()) + 0.5) + 1 + pad_px)
    y1 = min(m.height_px, math.floor(float(pts_px[:, 1].max()) + 0.5) + 1 + pad_px)
    if x0 >= x1 or y0 >= y1:
        return None
    return (x0, y0, x1, y1)


def rect_of_points_3d(
    rig: StereoRig, cam: Cam, pts_unit: np.ndarray, pad_px: int = 2
) -> Rect | None:
    m = rig.model(cam)
    p_cam = rig.to_cam(cam, pts_unit)
    if np.any(p_cam[:, 2] <= 1e-3):
        return (0, 0, m.width_px, m.height_px)
    # A wide view with distortion can fold points far outside the image: then use all.
    xn, yn = p_cam[:, 0] / p_cam[:, 2], p_cam[:, 1] / p_cam[:, 2]
    if m.has_distortion and float(np.max(np.hypot(xn, yn))) > 1.0:
        return (0, 0, m.width_px, m.height_px)
    return rect_from_points(rig, cam, m.project_cam(p_cam), pad_px)


def sphere_hit(
    origin: np.ndarray, dirs: np.ndarray, centres: np.ndarray, radius_m: float
) -> tuple[np.ndarray, np.ndarray]:
    """Distances (``inf`` for a miss) and outward normals of rays against spheres.

    ``centres`` is (N, 3) (one centre for each ray) or (1, 3) (one centre for all the rays).
    """
    oc = origin[None, :] - np.broadcast_to(centres, dirs.shape)
    b = np.einsum("ij,ij->i", dirs, oc)
    c = np.einsum("ij,ij->i", oc, oc) - radius_m * radius_m
    disc = b * b - c
    t = np.full(dirs.shape[0], np.inf)
    hit = disc >= 0.0
    t[hit] = -b[hit] - np.sqrt(disc[hit])
    t[t <= 0.0] = np.inf
    p = oc + dirs * np.where(np.isfinite(t), t, 0.0)[:, None]
    return t, p / radius_m


# ----------------------------------------------------------------- objects of task V2-T1


@dataclass(frozen=True, slots=True, eq=False)
class Ball:
    """The ball of the shot: at rest before the impact, then on the club face (a contact phase,
    if the flight has one) and in flight (``BallFlight``).

    The ball is not static: it is at rest only for the flashes before the impact. Thus the ball
    at rest gets the light of each flash before the impact, and not of the flashes after it.
    Without a contact phase the impact is at the launch.
    """

    flight: BallFlight
    radius_m: float = BALL_RADIUS_M
    albedo: float = 0.90
    name: str = "ball"
    static: bool = False

    def moves(self, t0_us: float, t1_us: float) -> bool:
        return t1_us > self.flight.impact_us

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
        uniq, inv = np.unique(t_us, return_inverse=True)
        centres = self.flight.position_unit(uniq)
        dist, normal = sphere_hit(
            origin, dirs, centres[:1] if uniq.size == 1 else centres[inv], self.radius_m
        )
        return Hit(dist, normal, np.full(dirs.shape[0], self.albedo))


@dataclass(frozen=True, slots=True, eq=False)
class Tee:
    """A simple tee: a vertical cylinder (fixture Z) from the mat to below the ball.

    The top of the cylinder touches the ball at rest: ``top = z_ball - sqrt(R^2 - r^2)``.
    Static: it gets the light of all the flashes.
    """

    geometry: SessionGeometry
    x_fixture_m: float
    y_fixture_m: float
    top_fixture_m: float
    radius_m: float = 0.0025
    albedo: float = 0.80
    name: str = "tee"
    static: bool = True

    def moves(self, t0_us: float, t1_us: float) -> bool:
        return False

    def bounds(self, rig: StereoRig, cam: Cam, t0_us: float, t1_us: float) -> Rect | None:
        r = self.radius_m
        corners_f = np.array(
            [
                [self.x_fixture_m + sx * r, self.y_fixture_m + sy * r, z]
                for sx in (-1, 1)
                for sy in (-1, 1)
                for z in (0.0, self.top_fixture_m)
            ]
        )
        return rect_of_points_3d(rig, cam, self.geometry.fixture_to_unit(corners_f))

    def intersect(self, origin: np.ndarray, dirs: np.ndarray, t_us: np.ndarray) -> Hit:
        g = self.geometry
        o = g.unit_to_fixture(origin)
        d = g.dir_to_fixture(dirs)
        ox, oy = o[0] - self.x_fixture_m, o[1] - self.y_fixture_m
        a = d[:, 0] ** 2 + d[:, 1] ** 2
        b = ox * d[:, 0] + oy * d[:, 1]
        c = ox * ox + oy * oy - self.radius_m**2
        disc = b * b - a * c
        n = dirs.shape[0]
        dist = np.full(n, np.inf)
        normal_f = np.zeros((n, 3))
        ok = (disc >= 0.0) & (a > 1e-18)
        t_side = np.full(n, np.inf)
        t_side[ok] = (-b[ok] - np.sqrt(disc[ok])) / a[ok]
        z = o[2] + t_side * d[:, 2]
        side = ok & (t_side > 0) & (z >= 0.0) & (z <= self.top_fixture_m)
        dist[side] = t_side[side]
        normal_f[side, 0] = (ox + t_side[side] * d[side, 0]) / self.radius_m
        normal_f[side, 1] = (oy + t_side[side] * d[side, 1]) / self.radius_m
        # Top cap (the cup under the ball).
        with np.errstate(divide="ignore", invalid="ignore"):
            t_cap = (self.top_fixture_m - o[2]) / d[:, 2]
        px = ox + t_cap * d[:, 0]
        py = oy + t_cap * d[:, 1]
        cap = (t_cap > 0) & (px * px + py * py <= self.radius_m**2) & (t_cap < dist)
        dist[cap] = t_cap[cap]
        normal_f[cap] = (0.0, 0.0, 1.0)
        return Hit(dist, g.dir_to_unit(normal_f), np.full(n, self.albedo))


@dataclass(frozen=True, slots=True, eq=False)
class Mat:
    """The mat: the plane fixture Z = 0 (the base of the fixture is on the mat). Static.

    The plane has no edge: it also stands for the floor around the mat.
    """

    geometry: SessionGeometry
    albedo: float = 0.12
    name: str = "mat"
    static: bool = True

    def moves(self, t0_us: float, t1_us: float) -> bool:
        return False

    def bounds(self, rig: StereoRig, cam: Cam, t0_us: float, t1_us: float) -> Rect | None:
        m = rig.model(cam)
        return (0, 0, m.width_px, m.height_px)

    def intersect(self, origin: np.ndarray, dirs: np.ndarray, t_us: np.ndarray) -> Hit:
        level = self.geometry.level_unit
        p0 = self.geometry.t_unit_fixture
        denom = dirs @ level
        h = float((origin - p0) @ level)  # height of the camera above the mat
        n = dirs.shape[0]
        dist = np.full(n, np.inf)
        if h > 0:
            down = denom < -1e-12
            dist[down] = -h / denom[down]
        normal = np.broadcast_to(level, (n, 3))
        return Hit(dist, normal, np.full(n, self.albedo))
