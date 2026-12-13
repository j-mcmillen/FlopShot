"""The quick tests of ``ClubHead.intersect`` (the bounding spheres of the head parts and the line
test of the shaft) give the same hits, bit for bit, as the first method.

``_reference_intersect`` is the method of the club before the change for speed (the pull
request of the render speed). The new method must give the same distance, normal and albedo
for each ray: also for rays that touch the limit of a bounding sphere or of the shaft test. A
different selection of rays changes the input of a matrix product, and the matrix product of
the BLAS library can then give other last bits for the other rays.
"""

from __future__ import annotations

import numpy as np
import pytest

from flopshot.synth.flight import ShotSpec
from flopshot.synth.geometry import place_unit
from flopshot.synth.objects import ClubOptions, club_shot, make_club
from flopshot.synth.objects.club import ClubHead, _turn
from flopshot.synth.objects.shapes import Cylinder, bounding_sphere, rotation
from flopshot.synth.scene import Hit


def _reference_near_line(
    club: ClubHead,
    cyl: Cylinder,
    o: np.ndarray,
    d: np.ndarray,
    inv: np.ndarray,
    cos_u: np.ndarray,
    sin_u: np.ndarray,
) -> np.ndarray:
    k = club.path.axis_fixture
    c = club.path.centre_fixture_m
    nk = cos_u.size
    base = c + _turn(np.broadcast_to(cyl.base - c, (nk, 3)), k, cos_u, sin_u)
    ax = _turn(np.broadcast_to(cyl.axis, (nk, 3)), k, cos_u, sin_u)
    if nk > 1:
        base, ax = base[inv], ax[inv]
    else:
        base, ax = base[0], ax[0]
    w = o - base
    dx, dy, dz = d[:, 0], d[:, 1], d[:, 2]
    if nk > 1:
        ax_x, ax_y, ax_z = ax[:, 0], ax[:, 1], ax[:, 2]
        wx, wy, wz = w[:, 0], w[:, 1], w[:, 2]
    else:
        ax_x, ax_y, ax_z = ax
        wx, wy, wz = w
    cx = dy * ax_z - dz * ax_y
    cy = dz * ax_x - dx * ax_z
    cz = dx * ax_y - dy * ax_x
    nn = cx * cx + cy * cy + cz * cz
    num = cx * wx + cy * wy + cz * wz
    r2 = cyl.radius_m * cyl.radius_m
    near = (num * num <= r2 * nn) | (nn < 1e-18)
    dd = dx * dx + dy * dy + dz * dz
    da = dx * ax_x + dy * ax_y + dz * ax_z
    wa = wx * ax_x + wy * ax_y + wz * ax_z
    wd = wx * dx + wy * dy + wz * dz
    with np.errstate(divide="ignore", invalid="ignore"):
        s_axis = (dd * wa - da * wd) / nn
    inside = ~np.isfinite(s_axis) | (
        (s_axis >= -cyl.radius_m) & (s_axis <= cyl.length_m + cyl.radius_m)
    )
    return near & inside


def _reference_masks(
    club: ClubHead, origin: np.ndarray, dirs: np.ndarray, t_us: np.ndarray
) -> list[np.ndarray]:
    """The quick tests of the first method, one mask for each part."""
    g = club.geometry
    o = g.unit_to_fixture(origin)
    d = g.dir_to_fixture(dirs)
    uniq, inv = np.unique(np.asarray(t_us, dtype=np.float64), return_inverse=True)
    inv = inv.reshape(-1)
    ang = club.path.angle_rad(uniq)
    cos_u, sin_u = np.cos(ang), np.sin(ang)
    k = club.path.axis_fixture
    c = club.path.centre_fixture_m
    one = uniq.size == 1
    masks = []
    for shape in club.parts.all():
        if shape is club.parts.shaft:
            masks.append(_reference_near_line(club, shape, o, d, inv, cos_u, sin_u))
            continue
        centre, radius = bounding_sphere(shape)
        cen = c + _turn(np.broadcast_to(centre - c, (uniq.size, 3)), k, cos_u, sin_u)
        oc = o[None, :] - (cen if one else cen[inv])
        b = np.einsum("ij,ij->i", d, oc)
        cc = np.einsum("ij,ij->i", oc, oc) - radius * radius
        a = np.einsum("ij,ij->i", d, d)
        masks.append((b * b - a * cc >= 0.0) & ((cc < 0.0) | (b < 0.0)))
    return masks


def _reference_intersect(
    club: ClubHead, origin: np.ndarray, dirs: np.ndarray, t_us: np.ndarray
) -> Hit:
    """``ClubHead.intersect`` before the change for speed."""
    g = club.geometry
    o = g.unit_to_fixture(origin)
    d = g.dir_to_fixture(dirs)
    n_rays = d.shape[0]
    uniq, inv = np.unique(np.asarray(t_us, dtype=np.float64), return_inverse=True)
    inv = inv.reshape(-1)
    ang = club.path.angle_rad(uniq)
    cos_u, sin_u = np.cos(ang), np.sin(ang)
    k = club.path.axis_fixture
    c = club.path.centre_fixture_m
    one = uniq.size == 1
    shapes = club.parts.all()
    masks = _reference_masks(club, origin, dirs, t_us)
    sel = np.nonzero(np.logical_or.reduce(masks))[0]
    dist = np.full(n_rays, np.inf)
    normal_u = np.zeros((n_rays, 3))
    albedo = np.zeros(n_rays)
    if sel.size == 0:
        return Hit(dist, normal_u, albedo)
    if one:
        r = rotation(k, float(ang[0]))
        o_a: np.ndarray = c + (o - c) @ r
        d_a = d[sel] @ r
    else:
        cs = cos_u[inv[sel]]
        sn = sin_u[inv[sel]]
        o_a = c + _turn(np.broadcast_to(o - c, (sel.size, 3)), k, cs, -sn)
        d_a = _turn(d[sel], k, cs, -sn)
    best = np.full(sel.size, np.inf)
    nrm = np.zeros((sel.size, 3))
    alb = np.zeros(sel.size)
    for shape, may in zip(shapes, masks, strict=True):
        sub = np.nonzero(may[sel])[0]
        if sub.size == 0:
            continue
        h = shape.hit(o_a if one else o_a[sub], d_a[sub])
        closer = h.dist < best[sub]
        idx = sub[closer]
        best[idx] = h.dist[closer]
        nrm[idx] = h.normal[closer]
        alb[idx] = h.albedo[closer]
    found = np.nonzero(np.isfinite(best))[0]
    if found.size:
        n_now = nrm[found] @ r.T if one else _turn(nrm[found], k, cs[found], sn[found])
        hit_rays = sel[found]
        dist[hit_rays] = best[found]
        normal_u[hit_rays] = g.dir_to_unit(n_now)
        albedo[hit_rays] = alb[found]
    return Hit(dist, normal_u, albedo)


def _club(club_label: str, shaft: bool = True) -> ClubHead:
    geometry = place_unit(0.6)
    options = ClubOptions(shaft=shaft)
    shot = ShotSpec(
        ball_speed_mps=60.0, vla_deg=12.0, hla_deg=1.5, launch_us=1_000_000.0, club_speed_mps=42.0
    )
    shot = club_shot(shot, options, club_label)
    return make_club(shot, geometry, options, club_label)


def _limit_rays(club: ClubHead, t_us: float) -> np.ndarray:
    """Directions (unit frame, from the origin of camera A) of rays that touch the limits of the
    quick tests at ``t_us``: tangent to each bounding sphere, through the ends of the shaft
    test (``-radius`` and ``length + radius`` along the axis) and at the radius of the shaft."""
    g = club.geometry
    k = club.path.axis_fixture
    c = club.path.centre_fixture_m
    ang = float(club.path.angle_rad(np.array([t_us]))[0])
    cos_u, sin_u = np.array([np.cos(ang)]), np.array([np.sin(ang)])

    def now(p: np.ndarray) -> np.ndarray:
        return c + _turn((p - c)[None, :], k, cos_u, sin_u)[0]

    o = g.unit_to_fixture(np.zeros(3))
    targets = []
    for shape in club.parts.all():
        if isinstance(shape, Cylinder) and shape is club.parts.shaft:
            base = now(shape.base)
            ax = _turn(shape.axis[None, :], k, cos_u, sin_u)[0]
            side = np.cross(ax, base - o)
            side /= np.linalg.norm(side)
            for s in (-shape.radius_m, 0.0, shape.length_m, shape.length_m + shape.radius_m):
                for r in (0.0, shape.radius_m, -shape.radius_m):
                    targets.append(base + ax * s + side * r)
            continue
        centre, radius = bounding_sphere(shape)
        cen = now(centre)
        to = cen - o
        dist = np.linalg.norm(to)
        u = to / dist
        perp = np.cross(u, np.array([0.0, 0.0, 1.0]))
        perp /= np.linalg.norm(perp)
        perp2 = np.cross(u, perp)
        # Tangent rays: the angle asin(radius / dist) from the centre direction.
        s = radius / dist
        for p in (perp, -perp, perp2, -perp2):
            targets.append(o + (u * np.sqrt(1.0 - s * s) + p * s) * dist)
    fixture_dirs = np.array(targets) - o
    dirs = g.dir_to_unit(fixture_dirs)
    # Each limit ray, and rays a few last bits beside it.
    out = [dirs]
    for steps in (1, 2, 4):
        out.append(np.nextafter(dirs, dirs + 1.0 * steps))
        out.append(np.nextafter(dirs, dirs - 1.0 * steps))
    return np.concatenate(out)


def _same(a: Hit, b: Hit) -> bool:
    return (
        a.dist_m.tobytes() == b.dist_m.tobytes()
        and np.ascontiguousarray(a.normal_unit).tobytes()
        == np.ascontiguousarray(b.normal_unit).tobytes()
        and a.albedo.tobytes() == b.albedo.tobytes()
    )


@pytest.mark.parametrize(("club_label", "shaft"), [("DR", True), ("7i", True), ("PW", False)])
def test_the_rays_at_the_limits_of_the_quick_tests(club_label: str, shaft: bool) -> None:
    club = _club(club_label, shaft)
    origin = np.zeros(3)
    for t in (club.path.impact_us - 300.0, club.path.impact_us + 100.0, club.path.separation_us):
        dirs = _limit_rays(club, t)
        one = np.full(dirs.shape[0], t)
        assert _same(
            club.intersect(origin, dirs, one), _reference_intersect(club, origin, dirs, one)
        )
        # Many times (the rays of the motion blur): each ray its own time near ``t``.
        many = t + np.linspace(-20.0, 20.0, dirs.shape[0])
        assert _same(
            club.intersect(origin, dirs, many), _reference_intersect(club, origin, dirs, many)
        )


def test_the_masks_of_the_rays_at_the_limits() -> None:
    """The quick tests select the same rays as the first method (also at their limits)."""
    club = _club("DR")
    t = club.path.impact_us + 50.0
    dirs = _limit_rays(club, t)
    one = np.full(dirs.shape[0], t)
    ref = _reference_masks(club, np.zeros(3), dirs, one)
    new = club.quick_masks(np.zeros(3), dirs, one)
    assert len(new) == len(ref)
    for a, b in zip(new, ref, strict=True):
        assert np.array_equal(a, b)
    # Some rays pass the limits and some do not: the test has rays on both sides.
    union = np.logical_or.reduce(ref)
    assert union.any() and not union.all()


def test_a_club_behind_the_ray_origin_is_not_a_candidate() -> None:
    """The rays in the opposite direction: their lines pass through the bounding spheres
    (``b * b - a * cc >= 0``), but the spheres are behind the origin. With one time only the
    condition ``b < 0`` removes them (``_quick``). A different selection changes the rows of
    the matrix products in ``intersect``, thus the masks must be the same as before."""
    club = _club("DR")
    t = club.path.impact_us + 50.0
    dirs = _limit_rays(club, t)
    back = -dirs
    one = np.full(back.shape[0], t)
    ref = _reference_masks(club, np.zeros(3), back, one)
    new = club.quick_masks(np.zeros(3), back, one)
    for a, b in zip(new, ref, strict=True):
        assert np.array_equal(a, b)
    # The forward rays are candidates of the head parts, the backward rays are not.
    forward = club.quick_masks(np.zeros(3), dirs, one)
    n_head = len(club.parts.head)
    assert np.logical_or.reduce(forward[:n_head]).any()
    assert not np.logical_or.reduce(new[:n_head]).any()
    both = np.concatenate([dirs, back])
    times = np.full(both.shape[0], t)
    assert _same(
        club.intersect(np.zeros(3), both, times),
        _reference_intersect(club, np.zeros(3), both, times),
    )


def test_random_rays_give_the_hits_of_the_first_method() -> None:
    rng = np.random.default_rng(7)
    for label in ("DR", "7i", "PW"):
        club = _club(label)
        head = club.geometry.fixture_to_unit(club.path.face_impact_fixture_m)
        n = 4000
        dirs = head[None, :] + rng.normal(0.0, 0.06, size=(n, 3))
        for t_us in (
            np.full(n, club.path.impact_us + 200.0),
            club.path.impact_us + rng.uniform(-500.0, 900.0, n),
        ):
            got = club.intersect(np.zeros(3), dirs, t_us)
            assert np.isfinite(got.dist_m).sum() > 100
            assert _same(got, _reference_intersect(club, np.zeros(3), dirs, t_us))
