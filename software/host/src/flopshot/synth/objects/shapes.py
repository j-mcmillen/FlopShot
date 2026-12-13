"""Simple solid shapes for the scene objects of task V2-T3, and a composite object.

Each shape gives the first intersection of rays with its surface (``hit``) and the corners of
a box that contains it (``corners``, for the pixel rectangle of ``SceneObject.bounds``). The
shapes are in one frame (the fixture frame for the objects of this package). The rays can
have one origin ``(3,)`` or one origin for each ray ``(N, 3)``; the directions are ``(N, 3)``
and need not be unit vectors (the distance is then in units of the direction length).

A shape has an albedo: a number, or a function of the hit point in the frame of the shape
(an albedo function: a pattern on the surface). An albedo above 1 is a simple model of a
patch that reflects more light to the camera than a white matte surface (a glare patch).

``Composite`` is a ``SceneObject`` from shapes in the fixture frame, with an optional
movement (a translation that is a function of the time). The renderer core does not change
(``flopshot.synth.scene``).
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

import numpy as np

from flopshot.synth.camera import Cam, StereoRig
from flopshot.synth.geometry import SessionGeometry
from flopshot.synth.scene import Hit, Rect, rect_of_points_3d

AlbedoFn = Callable[[np.ndarray], np.ndarray]
"""An albedo function: points ``(N, 3)`` in the frame of the shape to albedo ``(N,)``."""

_EPS = 1e-12


def rotation(axis: np.ndarray, angle_rad: float | np.ndarray) -> np.ndarray:
    """Rotation matrices about ``axis`` (Rodrigues). One angle: (3, 3). N angles: (N, 3, 3)."""
    a = np.asarray(axis, dtype=np.float64)
    n = float(np.linalg.norm(a))
    ang = np.asarray(angle_rad, dtype=np.float64)
    if n < _EPS:
        eye = np.eye(3)
        return eye if ang.ndim == 0 else np.broadcast_to(eye, (*ang.shape, 3, 3)).copy()
    a = a / n
    k = np.array([[0.0, -a[2], a[1]], [a[2], 0.0, -a[0]], [-a[1], a[0], 0.0]])
    s = np.sin(ang)[..., None, None]
    c = np.cos(ang)[..., None, None]
    return np.eye(3) + s * k + (1.0 - c) * (k @ k)


def rotation_vector(rvec: np.ndarray) -> np.ndarray:
    """The rotation matrix of a rotation vector (axis x angle in radians)."""
    r = np.asarray(rvec, dtype=np.float64)
    return rotation(r, float(np.linalg.norm(r)))


def _rows(o: np.ndarray, n: int) -> np.ndarray:
    o = np.asarray(o, dtype=np.float64)
    return np.broadcast_to(o, (n, 3)) if o.ndim == 1 else o


def _albedo(albedo: float | AlbedoFn, p_local: np.ndarray, hit: np.ndarray) -> np.ndarray:
    out = np.zeros(hit.shape[0])
    if callable(albedo):
        if np.any(hit):
            out[hit] = albedo(p_local[hit])
    else:
        out[hit] = float(albedo)
    return out


@dataclass(frozen=True, slots=True, eq=False)
class ShapeHit:
    """Distance (``inf`` for no hit), outward unit normal and albedo, in the shape frame."""

    dist: np.ndarray
    normal: np.ndarray
    albedo: np.ndarray


def _local(
    o: np.ndarray, d: np.ndarray, centre: np.ndarray, axes: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """Ray origins and directions in the frame of a shape (``axes``: columns are the local
    axes in the parent frame)."""
    n = d.shape[0]
    return (_rows(o, n) - centre) @ axes, d @ axes


@dataclass(frozen=True, slots=True, eq=False)
class Ellipsoid:
    """An ellipsoid: ``centre``, ``axes`` (columns: the directions of the semi-axes) and the
    semi-axes ``semi_m``. A sphere is an ellipsoid with three equal semi-axes."""

    centre: np.ndarray
    semi_m: tuple[float, float, float]
    axes: np.ndarray = field(default_factory=lambda: np.eye(3))
    albedo: float | AlbedoFn = 0.5

    def hit(self, o: np.ndarray, d: np.ndarray) -> ShapeHit:
        semi = np.asarray(self.semi_m, dtype=np.float64)
        ol, dl = _local(o, d, np.asarray(self.centre, dtype=np.float64), self.axes)
        p, q = ol / semi, dl / semi
        a = np.einsum("ij,ij->i", q, q)
        b = np.einsum("ij,ij->i", p, q)
        c = np.einsum("ij,ij->i", p, p) - 1.0
        disc = b * b - a * c
        n = d.shape[0]
        t = np.full(n, np.inf)
        ok = (disc >= 0.0) & (a > _EPS)
        t[ok] = (-b[ok] - np.sqrt(disc[ok])) / a[ok]
        t[t <= 0.0] = np.inf
        hit = np.isfinite(t)
        pl = ol + dl * np.where(hit, t, 0.0)[:, None]
        nl = pl / (semi * semi)
        nl /= np.maximum(np.linalg.norm(nl, axis=1), _EPS)[:, None]
        return ShapeHit(t, nl @ self.axes.T, _albedo(self.albedo, pl, hit))

    def corners(self) -> np.ndarray:
        semi = np.asarray(self.semi_m, dtype=np.float64)
        signs = np.array([[x, y, z] for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)], float)
        return np.asarray(self.centre, dtype=np.float64) + (signs * semi) @ self.axes.T


def sphere(centre: Sequence[float] | np.ndarray, radius_m: float, albedo: float | AlbedoFn):
    """A sphere as an ``Ellipsoid``."""
    return Ellipsoid(np.asarray(centre, dtype=np.float64), (radius_m,) * 3, albedo=albedo)


@dataclass(frozen=True, slots=True, eq=False)
class Box:
    """A box: ``centre``, ``axes`` (columns) and the half sizes ``half_m``."""

    centre: np.ndarray
    half_m: tuple[float, float, float]
    axes: np.ndarray = field(default_factory=lambda: np.eye(3))
    albedo: float | AlbedoFn = 0.5

    def hit(self, o: np.ndarray, d: np.ndarray) -> ShapeHit:
        half = np.asarray(self.half_m, dtype=np.float64)
        ol, dl = _local(o, d, np.asarray(self.centre, dtype=np.float64), self.axes)
        with np.errstate(divide="ignore", invalid="ignore"):
            inv = 1.0 / dl
            t1 = (-half - ol) * inv
            t2 = (half - ol) * inv
        # A direction component of 0: the ray is inside the slab or never.
        flat = np.abs(dl) < _EPS
        inside = np.abs(ol) <= half
        t1 = np.where(flat, np.where(inside, -np.inf, np.inf), t1)
        t2 = np.where(flat, np.where(inside, np.inf, -np.inf), t2)
        lo = np.minimum(t1, t2)
        hi = np.maximum(t1, t2)
        tmin = lo.max(axis=1)
        tmax = hi.min(axis=1)
        n = d.shape[0]
        t = np.where((tmax >= tmin) & (tmin > 0.0), tmin, np.inf)
        hit = np.isfinite(t)
        k = np.argmax(lo, axis=1)
        nl = np.zeros((n, 3))
        sign = -np.sign(dl[np.arange(n), k])
        nl[np.arange(n), k] = np.where(sign == 0, 1.0, sign)
        pl = ol + dl * np.where(hit, t, 0.0)[:, None]
        return ShapeHit(t, nl @ self.axes.T, _albedo(self.albedo, pl, hit))

    def corners(self) -> np.ndarray:
        half = np.asarray(self.half_m, dtype=np.float64)
        signs = np.array([[x, y, z] for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)], float)
        return np.asarray(self.centre, dtype=np.float64) + (signs * half) @ self.axes.T


def axes_from_z(axis: np.ndarray) -> np.ndarray:
    """Columns: two unit vectors perpendicular to ``axis``, then ``axis`` (right-handed)."""
    z = np.asarray(axis, dtype=np.float64)
    z = z / np.linalg.norm(z)
    helper = np.array([1.0, 0.0, 0.0]) if abs(z[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
    x = np.cross(helper, z)
    x /= np.linalg.norm(x)
    return np.stack([x, np.cross(z, x), z], axis=1)


@dataclass(frozen=True, slots=True, eq=False)
class Cylinder:
    """A solid cylinder with flat ends: from ``base`` along the unit vector ``axis`` for
    ``length_m``, radius ``radius_m``."""

    base: np.ndarray
    axis: np.ndarray
    radius_m: float
    length_m: float
    albedo: float | AlbedoFn = 0.5
    #: ``axes_from_z(axis)``, calculated one time (the club calls ``hit`` many times).
    axes: np.ndarray = field(init=False, repr=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "axes", axes_from_z(self.axis))

    def hit(self, o: np.ndarray, d: np.ndarray) -> ShapeHit:
        axes = self.axes
        ol, dl = _local(o, d, np.asarray(self.base, dtype=np.float64), axes)
        r2 = self.radius_m * self.radius_m
        n = d.shape[0]
        a = dl[:, 0] ** 2 + dl[:, 1] ** 2
        b = ol[:, 0] * dl[:, 0] + ol[:, 1] * dl[:, 1]
        c = ol[:, 0] ** 2 + ol[:, 1] ** 2 - r2
        disc = b * b - a * c
        t_side = np.full(n, np.inf)
        ok = (disc >= 0.0) & (a > _EPS)
        t_side[ok] = (-b[ok] - np.sqrt(disc[ok])) / a[ok]
        z = ol[:, 2] + t_side * dl[:, 2]
        side = ok & (t_side > 0.0) & (z >= 0.0) & (z <= self.length_m)
        t = np.where(side, t_side, np.inf)
        nl = np.zeros((n, 3))
        ps = ol + dl * np.where(side, t_side, 0.0)[:, None]
        nl[side, 0] = ps[side, 0] / self.radius_m
        nl[side, 1] = ps[side, 1] / self.radius_m
        for z_cap, nz in ((0.0, -1.0), (self.length_m, 1.0)):
            with np.errstate(divide="ignore", invalid="ignore"):
                tc = (z_cap - ol[:, 2]) / dl[:, 2]
            px = ol[:, 0] + tc * dl[:, 0]
            py = ol[:, 1] + tc * dl[:, 1]
            cap = np.isfinite(tc) & (tc > 0.0) & (px * px + py * py <= r2) & (tc < t)
            t[cap] = tc[cap]
            nl[cap] = (0.0, 0.0, nz)
        hit = np.isfinite(t)
        pl = ol + dl * np.where(hit, t, 0.0)[:, None]
        return ShapeHit(t, nl @ axes.T, _albedo(self.albedo, pl, hit))

    def near_axis(self, o: np.ndarray, d: np.ndarray) -> np.ndarray:
        """Rays whose line passes within the radius of the axis line (a quick test)."""
        a = np.asarray(self.axis, dtype=np.float64)
        w = (o - self.base) if o.ndim == 1 else (o - self.base[None, :])
        cr = np.cross(d, a)
        nn = np.einsum("ij,ij->i", cr, cr)
        num = cr @ w if w.ndim == 1 else np.einsum("ij,ij->i", cr, w)
        r2 = self.radius_m * self.radius_m
        # Parallel rays (nn about 0) go to the exact test.
        return (num * num <= r2 * nn) | (nn < 1e-18)

    def corners(self) -> np.ndarray:
        axes = self.axes
        r, length = self.radius_m, self.length_m
        local = np.array([[x, y, z] for x in (-r, r) for y in (-r, r) for z in (0.0, length)])
        return np.asarray(self.base, dtype=np.float64) + local @ axes.T


def _plane_hit(
    o: np.ndarray,
    d: np.ndarray,
    centre: np.ndarray,
    axes: np.ndarray,
    half_u: float,
    half_v: float,
    radius: float | None,
    albedo: float | AlbedoFn,
) -> ShapeHit:
    """A flat rectangle (``radius`` None) or disc in the plane of ``axes`` columns 0 and 1.
    Both sides reflect: the normal is turned toward the ray."""
    n = d.shape[0]
    normal_dir = axes[:, 2]
    denom = d @ normal_dir
    oc = centre - o
    num = oc @ normal_dir if oc.ndim == 1 else np.einsum("ij,j->i", oc, normal_dir)
    with np.errstate(divide="ignore", invalid="ignore"):
        t = num / denom
    front = np.nonzero(np.isfinite(t) & (t > 0.0))[0]
    dist = np.full(n, np.inf)
    out_n = np.zeros((n, 3))
    alb = np.zeros(n)
    if front.size == 0:
        return ShapeHit(dist, out_n, alb)
    tf = t[front]
    of = -oc if oc.ndim == 1 else -oc[front]
    p = of + d[front] * tf[:, None]  # relative to the centre
    u = p @ axes[:, 0]
    v = p @ axes[:, 1]
    if radius is None:
        inside = (np.abs(u) <= half_u) & (np.abs(v) <= half_v)
    else:
        inside = u * u + v * v <= radius * radius
    k = front[inside]
    dist[k] = tf[inside]
    sign = np.where(denom[k] > 0.0, -1.0, 1.0)
    out_n[k] = sign[:, None] * normal_dir[None, :]
    if callable(albedo):
        pl = np.stack([u[inside], v[inside], np.zeros(k.size)], axis=1)
        alb[k] = albedo(pl)
    else:
        alb[k] = float(albedo)
    return ShapeHit(dist, out_n, alb)


@dataclass(frozen=True, slots=True, eq=False)
class Rectangle:
    """A flat rectangle with no thickness: ``centre``, ``axes`` (columns: u, v, normal) and the
    half sizes ``half_u_m``, ``half_v_m``. The albedo function gets the points in the frame of
    the rectangle (u, v, 0). Both sides reflect (the normal is turned toward the ray)."""

    centre: np.ndarray
    axes: np.ndarray
    half_u_m: float
    half_v_m: float
    albedo: float | AlbedoFn = 0.5

    def hit(self, o: np.ndarray, d: np.ndarray) -> ShapeHit:
        return _plane_hit(
            o,
            d,
            np.asarray(self.centre, dtype=np.float64),
            self.axes,
            self.half_u_m,
            self.half_v_m,
            None,
            self.albedo,
        )

    def corners(self) -> np.ndarray:
        u, v = self.half_u_m, self.half_v_m
        local = np.array([[su * u, sv * v, 0.0] for su in (-1, 1) for sv in (-1, 1)])
        return np.asarray(self.centre, dtype=np.float64) + local @ self.axes.T


@dataclass(frozen=True, slots=True, eq=False)
class Disc:
    """A flat disc (no thickness): ``centre``, unit ``normal``, ``radius_m``. Both sides."""

    centre: np.ndarray
    normal: np.ndarray
    radius_m: float
    albedo: float | AlbedoFn = 0.5

    def hit(self, o: np.ndarray, d: np.ndarray) -> ShapeHit:
        r = self.radius_m
        return _plane_hit(
            o,
            d,
            np.asarray(self.centre, dtype=np.float64),
            axes_from_z(self.normal),
            r,
            r,
            r,
            self.albedo,
        )

    def corners(self) -> np.ndarray:
        return Rectangle(
            self.centre, axes_from_z(self.normal), self.radius_m, self.radius_m
        ).corners()


Shape = Ellipsoid | Box | Cylinder | Rectangle | Disc


def bounding_sphere(shape: Shape) -> tuple[np.ndarray, float]:
    """A sphere that contains the shape (from the corners of its box)."""
    pts = shape.corners()
    c = 0.5 * (pts.min(axis=0) + pts.max(axis=0))
    return c, float(np.max(np.linalg.norm(pts - c, axis=1)))


def _may_hit(o: np.ndarray, d: np.ndarray, centre: np.ndarray, radius: float) -> np.ndarray:
    """Rays that can hit a sphere (a quick test before the exact test of a shape)."""
    oc = (o - centre) if o.ndim == 1 else (o - centre[None, :])
    if oc.ndim == 1:
        b = d @ oc
        c = float(oc @ oc) - radius * radius
    else:
        b = np.einsum("ij,ij->i", d, oc)
        c = np.einsum("ij,ij->i", oc, oc) - radius * radius
    a = np.einsum("ij,ij->i", d, d)
    disc = b * b - a * c
    # The far intersection must be in front of the origin.
    return (disc >= 0.0) & ((c < 0.0) | (b < 0.0))


def nearest(shapes: Sequence[Shape], o: np.ndarray, d: np.ndarray) -> ShapeHit:
    """The nearest hit of all the shapes, for each ray. A quick test with a bounding sphere
    selects the rays for the exact test of each shape."""
    n = d.shape[0]
    dist = np.full(n, np.inf)
    normal = np.zeros((n, 3))
    albedo = np.zeros(n)
    o = np.asarray(o, dtype=np.float64)
    for s in shapes:
        centre, radius = bounding_sphere(s)
        if o.ndim == 1 and radius > 0.5 * float(np.linalg.norm(centre - o)):
            may = np.ones(n, dtype=bool)  # a large shape: the quick test removes few rays
        else:
            may = _may_hit(o, d, centre, radius)
        if isinstance(s, Cylinder):
            may &= s.near_axis(o, d)
        sel = np.nonzero(may)[0]
        if sel.size == 0:
            continue
        h = s.hit(o if o.ndim == 1 else o[sel], d[sel])
        closer = h.dist < dist[sel]
        k = sel[closer]
        dist[k] = h.dist[closer]
        normal[k] = h.normal[closer]
        albedo[k] = h.albedo[closer]
    return ShapeHit(dist, normal, albedo)


Offset = Callable[[np.ndarray], np.ndarray]
"""A movement: controller times (N,) in us to translations (N, 3) in the fixture frame."""


@dataclass(frozen=True, slots=True, eq=False)
class Composite:
    """A ``SceneObject`` from shapes in the fixture frame of ``geometry``.

    ``offset``: None for an object that does not move (static: it gets the light of all the
    flashes, vision-design.md section 5 fact 1). Else a translation of all the shapes as a
    function of the time of each ray; ``offset_max_m`` is its largest length.

    ``slow``: the object moves so slowly that it does not move in one frame (less than a small
    part of a pixel in the few milliseconds of the flashes). Then it is static for the
    renderer: one cast at the middle of the frame gets the light of all the flashes. The
    movement shows from one frame to the next (for example the watch frames).
    """

    geometry: SessionGeometry
    shapes: tuple[Shape, ...]
    name: str
    offset: Offset | None = None
    offset_max_m: float = 0.0
    full_image: bool = False
    slow: bool = False

    @property
    def static(self) -> bool:
        return self.offset is None or self.slow

    def moves(self, t0_us: float, t1_us: float) -> bool:
        return self.offset is not None and not self.slow

    def bounds(self, rig: StereoRig, cam: Cam, t0_us: float, t1_us: float) -> Rect | None:
        if self.full_image:
            m = rig.model(cam)
            return (0, 0, m.width_px, m.height_px)
        pts = np.concatenate([s.corners() for s in self.shapes])
        if self.offset is not None:
            times = np.linspace(t0_us, t1_us, 3)
            offs = self.offset(times)
            pts = np.concatenate([pts + off for off in offs])
        return rect_of_points_3d(rig, cam, self.geometry.fixture_to_unit(pts), pad_px=3)

    def intersect(self, origin: np.ndarray, dirs: np.ndarray, t_us: np.ndarray) -> Hit:
        g = self.geometry
        o = g.unit_to_fixture(origin)
        d = g.dir_to_fixture(dirs)
        if self.offset is not None:
            uniq, inv = np.unique(np.asarray(t_us, dtype=np.float64), return_inverse=True)
            o = o[None, :] - self.offset(uniq)[inv]
        h = nearest(self.shapes, o, d)
        return Hit(h.dist, g.dir_to_unit(h.normal), h.albedo)
