"""The marked ball with a set of dots or of bands (issue #102, task V8-T1): pattern A1 of the
ball marking jig, its variants, the bands on great circles and the candidate patterns
(``flopshot.synth.objects.marked``). All work is synthetic."""

from __future__ import annotations

import dataclasses
import hashlib
import json
from pathlib import Path

import numpy as np
import pytest

from flopshot.synth import (
    CameraModel,
    RenderSettings,
    ShotSpec,
    pattern_around_launch,
    place_unit,
    render_shot,
    stereo_rig,
)
from flopshot.synth import cli as synth_cli
from flopshot.synth.constants import BALL_RADIUS_M
from flopshot.synth.objects import SceneOptions, record_objects
from flopshot.synth.objects.marked import (
    A1_12_SMALL_DOTS,
    A1_FILE,
    LINES_3_ANGLES_DEG,
    BallPattern,
    BandSet,
    DotSet,
    candidate_bandset,
    candidate_dotset,
    candidate_names,
    candidate_pattern,
    dotset_a1,
    load_dotset,
    make_marked_ball,
)
from flopshot.synth.objects.shapes import rotation
from flopshot.synth.truth import read_truth

REPO = Path(__file__).resolve().parents[3]
JIG_FILE = REPO / "hardware" / "ball-marking-jig" / "dot-pattern-a1.json"
PACKAGE_FILE = (
    Path(__file__).resolve().parents[1] / "src" / "flopshot" / "synth" / "objects" / A1_FILE
)
FLAT = RenderSettings(shading="flat")
#: The camera of the nominal design: 1280 x 800, f = 1333.3 px, no distortion.
FULL = CameraModel(
    fx_px=1333.3, fy_px=1333.3, cx_px=639.5, cy_px=399.5, width_px=1280, height_px=800
)
MARK_ALBEDO = 0.08
BALL_ALBEDO = 0.90
SHOT = ShotSpec(ball_speed_mps=50.0, vla_deg=15.0, hla_deg=1.0, launch_us=1_000_000.0)


def unit_sphere(n: int) -> np.ndarray:
    """``n`` directions of a Fibonacci sphere (nearly equal areas)."""
    i = np.arange(n) + 0.5
    phi = np.arccos(1.0 - 2.0 * i / n)
    th = np.pi * (1.0 + 5.0**0.5) * i
    return np.stack([np.cos(th) * np.sin(phi), np.sin(th) * np.sin(phi), np.cos(phi)], axis=1)


def random_rotations(n: int, seed: int) -> np.ndarray:
    q = np.random.default_rng(seed).normal(size=(n, 4))
    q /= np.linalg.norm(q, axis=1)[:, None]
    w, x, y, z = q.T
    return np.stack(
        [
            1 - 2 * (y * y + z * z),
            2 * (x * y - z * w),
            2 * (x * z + y * w),
            2 * (x * y + z * w),
            1 - 2 * (x * x + z * z),
            2 * (y * z - x * w),
            2 * (x * z - y * w),
            2 * (y * z + x * w),
            1 - 2 * (x * x + y * y),
        ],
        axis=1,
    ).reshape(-1, 3, 3)


def turn(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """The smallest rotation that turns the unit vector ``a`` onto the unit vector ``b``."""
    axis = np.cross(a, b)
    if np.linalg.norm(axis) < 1e-12:
        axis = np.cross(a, [1.0, 0.0, 0.0] if abs(a[0]) < 0.9 else [0.0, 1.0, 0.0])
    return rotation(axis, float(np.arccos(np.clip(a @ b, -1.0, 1.0))))


# ---------------------------------------------------------------- the data of pattern A1


def test_the_copy_in_the_package_is_equal_to_the_file_of_the_jig() -> None:
    jig = JIG_FILE.read_bytes().replace(b"\r\n", b"\n")
    package = PACKAGE_FILE.read_bytes().replace(b"\r\n", b"\n")
    assert json.loads(package) == json.loads(jig)
    assert package == jig


def test_a1_has_the_dots_of_the_jig() -> None:
    a1 = dotset_a1()
    data = json.loads(JIG_FILE.read_text(encoding="utf-8"))
    assert a1.name == "a1"
    assert len(a1.directions_ball) == 24
    radii = np.array(a1.radii_m)
    assert np.count_nonzero(np.isclose(radii, 1.75e-3)) == 18
    assert np.count_nonzero(np.isclose(radii, 2.75e-3)) == 6
    for dot, d, r in zip(data["dots"], a1.directions(), radii, strict=True):
        lat, lon = np.radians(dot["lat_deg"]), np.radians(dot["lon_deg"])
        from_angles = [np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)]
        assert d == pytest.approx(from_angles, abs=1e-5)
        assert r == pytest.approx(data["dot_diameter_mm"][dot["size"]] / 2000.0)
    large = [k + 1 for k in range(24) if radii[k] > 2e-3]
    assert large == [2, 5, 7, 10, 11, 24]
    assert dotset_a1() is a1  # read once


def test_load_dotset_reads_the_format_of_the_jig_file(tmp_path: Path) -> None:
    data = json.loads(JIG_FILE.read_text(encoding="utf-8"))
    data["dot_diameter_mm"] = {"small": 2.0, "large": 6.0}
    data["dots"] = data["dots"][:3]
    path = tmp_path / "pattern.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    d = load_dotset(path)
    assert d.name == data["name"]
    assert d.radii_m == pytest.approx([1e-3, 3e-3, 1e-3])
    assert load_dotset(path, name="x").name == "x"
    assert load_dotset(JIG_FILE, name="a1") == dotset_a1()


# ---------------------------------------------------------------- the dot set and the band set


def test_dotset_scaled_with_radii_and_subset() -> None:
    a1 = dotset_a1()
    big = a1.scaled(2.0, "big")
    assert big.name == "big" and big.directions_ball == a1.directions_ball
    assert big.radii_m == pytest.approx([2.0 * r for r in a1.radii_m])
    eq = a1.with_radii([2e-3] * 24, "eq")
    assert eq.radii_m == (2e-3,) * 24
    sub = a1.subset([3, 0], "sub")
    assert sub.directions_ball == (a1.directions_ball[3], a1.directions_ball[0])
    assert sub.radii_m == (a1.radii_m[3], a1.radii_m[0])
    # Lists and arrays become tuples of floats: the object is hashable.
    d = DotSet("arr", np.eye(3), np.array([1e-3, 2e-3, 3e-3]))
    assert isinstance(d.directions_ball[0], tuple) and isinstance(d.radii_m, tuple)
    hash(BallPattern("dotset", dotset=d))


@pytest.mark.parametrize(
    ("directions", "radii"),
    [
        ([], []),
        ([[1.0, 0.0, 0.0]], [1e-3, 1e-3]),
        ([[1.0, 0.0, 0.1]], [1e-3]),
        ([[1.0, 0.0, 0.0]], [0.0]),
        ([[1.0, 0.0, 0.0]], [BALL_RADIUS_M]),
        ([[np.nan, 0.0, 0.0]], [1e-3]),
    ],
)
def test_a_wrong_dot_set_is_refused(directions, radii) -> None:
    with pytest.raises(ValueError):
        DotSet("x", directions, radii)


def test_bandset_with_half_widths_and_with_normals() -> None:
    b = candidate_bandset("lines-3")
    w = b.with_half_widths([1e-3, 2e-3, 3e-3], "w")
    assert w.normals_ball == b.normals_ball and w.half_widths_m == (1e-3, 2e-3, 3e-3)
    tilted = b.with_normals(np.eye(3), "t")
    assert tilted.half_widths_m == b.half_widths_m
    assert tilted.normals_ball == ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
    with pytest.raises(ValueError):
        BandSet("x", [[1.0, 0.0, 0.0]], [1e-3, 1e-3])
    with pytest.raises(ValueError):
        BandSet("x", [[2.0, 0.0, 0.0]], [1e-3])
    with pytest.raises(ValueError):
        BandSet("x", [[1.0, 0.0, 0.0]], [-1e-3])


def test_the_kind_and_the_set_must_agree() -> None:
    with pytest.raises(ValueError):
        BallPattern("dotset")
    with pytest.raises(ValueError):
        BallPattern("bands")
    with pytest.raises(ValueError):
        BallPattern("dots", dotset=dotset_a1())
    with pytest.raises(ValueError):
        BallPattern("dotset", dotset=dotset_a1(), bandset=candidate_bandset("lines-2"))


def test_marked_is_the_union_of_the_dots_and_of_the_bands() -> None:
    rng = np.random.default_rng(3)
    n = rng.normal(size=(30000, 3))
    n /= np.linalg.norm(n, axis=1)[:, None]
    for name in ("a1", "a1-12", "a1-big"):
        d = candidate_dotset(name)
        expected = np.zeros(len(n), dtype=bool)
        for c, r in zip(d.directions(), d.radii_m, strict=True):
            expected |= np.arccos(np.clip(n @ c, -1, 1)) * BALL_RADIUS_M <= r
        assert np.array_equal(candidate_pattern(name).marked(n, BALL_RADIUS_M), expected)
    for name in ("lines-3", "lines-3-mixed", "lines-2"):
        b = candidate_bandset(name)
        expected = np.zeros(len(n), dtype=bool)
        for c, w in zip(b.normals(), b.half_widths_m, strict=True):
            # The arc distance from the great circle is asin(|n . normal|) x R.
            expected |= np.arcsin(np.abs(n @ c)) * BALL_RADIUS_M <= w
        assert np.array_equal(candidate_pattern(name).marked(n, BALL_RADIUS_M), expected)


#: SHA-256 (first 16 characters) of the masks of the kinds of the first values on 50 000
#: random directions (seed 102), made with the code before issue #102: the masks (and thus the
#: images) of these kinds do not change.
OLD_MASKS = {
    ("dots", 0.002): "c3a1abd6dcbd3b71",
    ("dots", 0.004): "19ca1c3eb5000c4a",
    ("line", 0.004): "4a3a21d4ebd314ed",
    ("logo", 0.004): "331d78db5e5a56b0",
    ("logo", 0.006): "067dd3a110c8b3ba",
}


@pytest.mark.parametrize(("kind", "size_m"), list(OLD_MASKS))
def test_the_kinds_of_the_first_values_do_not_change(kind: str, size_m: float) -> None:
    rng = np.random.default_rng(102)
    n = rng.normal(size=(50000, 3))
    n /= np.linalg.norm(n, axis=1)[:, None]
    mask = BallPattern(kind, size_m=size_m).marked(n, BALL_RADIUS_M)  # type: ignore[arg-type]
    digest = hashlib.sha256(np.packbits(mask).tobytes()).hexdigest()[:16]
    assert digest == OLD_MASKS[(kind, size_m)]
    assert "dotset" not in BallPattern(kind).json()  # type: ignore[arg-type]


# ---------------------------------------------------------------- the candidates


def test_the_candidates() -> None:
    names = candidate_names()
    assert names[:6] == ("a1", "a1-big", "a1-small", "a1-equal", "a1-12", "a1-6large")
    assert set(names) >= {"lines-3", "lines-3-wide", "lines-3-mixed", "lines-2"}
    assert names[-3:] == ("ref-dots6", "ref-line", "ref-logo")
    diameters_mm = {
        "a1": {3.5, 5.5},
        "a1-big": {4.5, 7.0},
        "a1-small": {2.5, 4.0},
        "a1-equal": {4.5},
        "a1-12": {3.5, 5.5},
        "a1-6large": {5.5},
    }
    a1 = dotset_a1()
    large = np.array(a1.radii_m) > 2e-3
    for name, sizes in diameters_mm.items():
        p = candidate_pattern(name, mark_albedo=0.1)
        assert p.kind == "dotset" and p.mark_albedo == 0.1 and p.dotset is not None
        assert p.dotset.name == name
        assert {round(2000.0 * r, 6) for r in p.dotset.radii_m} == sizes
    for name in ("a1-big", "a1-small"):
        r = np.array(candidate_dotset(name).radii_m)
        assert r[large].min() > r[~large].max()  # the same dots are large
    assert len(candidate_dotset("a1-12").radii_m) == 12
    assert len(candidate_dotset("a1-6large").radii_m) == 6
    widths_mm = {
        "lines-3": [2.0, 2.0, 2.0],
        "lines-3-wide": [3.5, 3.5, 3.5],
        "lines-3-mixed": [1.5, 2.5, 4.0],
        "lines-2": [2.0, 2.0],
    }
    for name, widths in widths_mm.items():
        p = candidate_pattern(name)
        assert p.kind == "bands" and p.bandset is not None
        assert [2000.0 * w for w in p.bandset.half_widths_m] == pytest.approx(widths)
    for name, kind in (("ref-dots6", "dots"), ("ref-line", "line"), ("ref-logo", "logo")):
        assert candidate_pattern(name) == BallPattern(kind)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        candidate_pattern("a2")


def visible_counts(dots: DotSet, views: np.ndarray) -> np.ndarray:
    """The number of dots within 55 degrees of each view direction."""
    return np.count_nonzero(views @ dots.directions().T >= np.cos(np.radians(55.0)), axis=1)


def test_a1_12_keeps_dots_in_each_view() -> None:
    views = unit_sphere(4000)
    c12 = visible_counts(candidate_dotset("a1-12"), views)
    assert c12.min() == 1
    assert np.count_nonzero(c12 == 1) == 74
    assert c12.mean() == pytest.approx(2.56, abs=0.01)
    assert visible_counts(dotset_a1(), views).min() == 2
    assert visible_counts(candidate_dotset("a1-6large"), views).min() == 0
    assert A1_12_SMALL_DOTS == (1, 14, 17, 18, 20, 22)


@pytest.mark.parametrize("name", ["a1", "a1-big", "a1-small", "a1-equal", "a1-12", "a1-6large"])
def test_no_two_dots_of_a_candidate_overlap(name: str) -> None:
    d = candidate_dotset(name)
    r = np.array(d.radii_m)
    centre = np.arccos(np.clip(d.directions() @ d.directions().T, -1, 1)) * BALL_RADIUS_M
    gap = centre - r[:, None] - r[None, :]
    np.fill_diagonal(gap, np.inf)
    # 1.2 mm: the smallest distance between two hole edges of the jig.
    assert gap.min() >= 1.2e-3


def line_mismatch_deg(normals: np.ndarray, rots: np.ndarray) -> np.ndarray:
    """For each rotation: the largest angle between a turned great circle and the nearest
    great circle of the pattern (degrees). 0: the rotation maps the pattern onto itself."""
    turned = np.einsum("rij,kj->rki", rots, normals)
    c = np.abs(np.einsum("rki,mi->rkm", turned, normals)).max(axis=2)
    return np.degrees(np.arccos(np.clip(c, 0.0, 1.0))).max(axis=1)


def test_lines_3_has_no_symmetry_and_lines_2_has_three_half_turns() -> None:
    n3 = candidate_bandset("lines-3").normals()
    angles = np.degrees(np.arccos(np.clip(n3 @ n3.T, -1, 1)))
    assert [angles[0, 1], angles[0, 2], angles[1, 2]] == pytest.approx(LINES_3_ANGLES_DEG)
    rots = random_rotations(50000, seed=5)
    angle = np.degrees(np.arccos(np.clip((np.trace(rots, axis1=1, axis2=2) - 1) / 2, -1, 1)))
    far = rots[angle > 20.0]
    # The search of the module found 11.5 degrees; random rotations give a larger minimum.
    assert line_mismatch_deg(n3, far).min() > 11.5
    n2 = candidate_bandset("lines-2").normals()
    assert np.degrees(np.arccos(n2[0] @ n2[1])) == pytest.approx(60.0)
    axes = [n2[0] + n2[1], n2[0] - n2[1], np.cross(n2[0], n2[1])]
    half_turns = np.array([rotation(a, np.pi) for a in axes])
    assert line_mismatch_deg(n2, half_turns) == pytest.approx([0, 0, 0], abs=1e-6)


# ---------------------------------------------------------------- the truth


@pytest.mark.parametrize("name", ["a1", "a1-12", "lines-3-mixed"])
def test_the_truth_has_each_dot_or_band(name: str) -> None:
    rig = stereo_rig(0.10, camera=FULL)
    g = place_unit(0.6)
    shot = SHOT
    pat = pattern_around_launch(shot.launch_us, before=1, after=2)
    p = candidate_pattern(name)
    t = record_objects(SceneOptions(marked_ball=p), shot, g, rig, pat)
    truth = json.loads(json.dumps(t.objects_truth))["marked_ball"]
    pt = truth["pattern"]
    assert pt["name"] == name and pt["mark_albedo"] == pytest.approx(0.08)
    assert "size_m" not in pt
    if p.dotset is not None:
        assert pt["kind"] == "dotset"
        assert pt["dot_directions_ball"] == pytest.approx(np.array(p.dotset.directions_ball))
        assert pt["dot_radii_m"] == pytest.approx(list(p.dotset.radii_m))
    else:
        assert p.bandset is not None
        assert pt["kind"] == "bands"
        assert pt["band_normals_ball"] == pytest.approx(np.array(p.bandset.normals_ball))
        assert pt["band_half_widths_m"] == pytest.approx(list(p.bandset.half_widths_m))
    assert len(truth["flashes"]) == 3


# ---------------------------------------------------------------- the rendered image


def render_at_rest(pattern: BallPattern, r0: np.ndarray):
    """Camera A, the nominal camera, flat light, no noise, no tee and no mat. One flash before
    the launch: the ball is at rest with ``r0``. Returns the darkness of each pixel (0: no
    mark, 1: a full mark), the ball centre (unit frame) and the rig."""
    rig = stereo_rig(0.10, camera=FULL)
    g = place_unit(0.6)
    shot = SHOT
    pat = pattern_around_launch(shot.launch_us, before=1, after=0)
    turned = dataclasses.replace(pattern, R0_unit_ball=tuple(tuple(row) for row in r0))
    ball = make_marked_ball(shot, g, turned)
    kw = dict(seed=None, tee=False, mat=False, settings=FLAT)
    on = render_shot(shot, g, rig, pat, ball=ball, **kw).electrons["a"]
    base = render_shot(shot, g, rig, pat, **kw).electrons["a"]
    ratio = np.divide(on, base, out=np.ones_like(on), where=base > 0.5 * base.max())
    darkness = (1.0 - ratio) / (1.0 - MARK_ALBEDO / BALL_ALBEDO)
    centre = shot.flight(g).position_unit(np.array([pat.flashes()[0].t_us]))[0]
    return darkness, centre, rig


def pixel(img: np.ndarray, xy: np.ndarray) -> float:
    return float(img[int(round(xy[1])), int(round(xy[0]))])


def test_a_render_of_a1_shows_the_dots_at_the_true_positions() -> None:
    a1 = dotset_a1()
    # A known orientation: dot 7 (large) to the camera, then a turn of 30 degrees about the
    # view axis.
    rig = stereo_rig(0.10, camera=FULL)
    g = place_unit(0.6)
    shot = SHOT
    c0 = shot.flight(g).position_unit(np.array([shot.launch_us - 1000.0]))[0]
    view = -c0 / np.linalg.norm(c0)
    r0 = rotation(view, np.radians(30.0)) @ turn(a1.directions()[6], view)
    dark, centre, rig = render_at_rest(candidate_pattern("a1"), r0)
    assert centre == pytest.approx(c0)
    seen = 0
    for d in a1.directions():
        n_unit = r0 @ d
        if n_unit @ view < 0.5:
            continue  # near the edge of the ball image or on the far side
        seen += 1
        xy = rig.project("a", centre + BALL_RADIUS_M * n_unit)[0]
        assert pixel(dark, xy) > 0.9
    assert seen >= 5
    # Points between the dots are not dark.
    rng = np.random.default_rng(4)
    tested = 0
    for n_unit in rng.normal(size=(400, 3)):
        n_unit /= np.linalg.norm(n_unit)
        if n_unit @ view < 0.5:
            continue
        gap = np.arccos(np.clip(a1.directions() @ (r0.T @ n_unit), -1, 1)) * BALL_RADIUS_M
        if np.all(gap - np.array(a1.radii_m) > 1.0e-3):
            tested += 1
            xy = rig.project("a", centre + BALL_RADIUS_M * n_unit)[0]
            assert pixel(dark, xy) < 0.05
    assert tested > 30


def projected_area_px(rig, centre: np.ndarray, ring_unit: np.ndarray) -> float:
    """The area (px^2) of the image of a closed curve on the ball (points (N, 3))."""
    xy = rig.project("a", centre + BALL_RADIUS_M * ring_unit)
    x, y = xy[:, 0], xy[:, 1]
    return 0.5 * abs(float(np.dot(x, np.roll(y, 1)) - np.dot(y, np.roll(x, 1))))


@pytest.mark.parametrize(("name", "dot"), [("a1", 6), ("a1", 7), ("a1-small", 7)])
def test_the_dot_radius_on_the_image(name: str, dot: int) -> None:
    """A dot in the middle of the ball image: the dark area (the sum of the darkness of the
    pixels) is the area of the projected edge of the dot."""
    dots = candidate_dotset(name)
    rig = stereo_rig(0.10, camera=FULL)
    g = place_unit(0.6)
    shot = SHOT
    c0 = shot.flight(g).position_unit(np.array([shot.launch_us - 1000.0]))[0]
    view = -c0 / np.linalg.norm(c0)
    r0 = turn(dots.directions()[dot], view)
    dark, centre, rig = render_at_rest(candidate_pattern(name), r0)
    alpha = dots.radii_m[dot] / BALL_RADIUS_M
    u = np.cross(view, [0.0, 1.0, 0.0])
    u /= np.linalg.norm(u)
    v = np.cross(view, u)
    phi = np.linspace(0.0, 2 * np.pi, 256, endpoint=False)
    ring = np.cos(alpha) * view + np.sin(alpha) * (
        np.cos(phi)[:, None] * u + np.sin(phi)[:, None] * v
    )
    expected = projected_area_px(rig, centre, ring)
    xy = rig.project("a", centre + BALL_RADIUS_M * view)[0]
    radius_px = np.sqrt(expected / np.pi)
    # A disc around the dot, with a margin, that does not reach the next dot (3.7 mm or more).
    yy, xx = np.mgrid[0 : dark.shape[0], 0 : dark.shape[1]]
    disc = np.hypot(xx - xy[0], yy - xy[1]) <= 1.5 * radius_px + 2.0
    measured = float(np.clip(dark[disc], 0.0, 1.0).sum())
    assert radius_px > 2.0  # a dot of a few pixels, as in the jig README
    assert np.sqrt(measured / np.pi) == pytest.approx(radius_px, rel=0.02)


@pytest.mark.parametrize("band", [0, 1, 2])
def test_the_band_width_on_the_image(band: int) -> None:
    """``lines-3-mixed``: each band through the middle of the ball image, across the view. The
    integral of the darkness along a profile across the band is the width of the band."""
    bands = candidate_bandset("lines-3-mixed")
    normals = bands.normals()
    rig = stereo_rig(0.10, camera=FULL)
    g = place_unit(0.6)
    shot = SHOT
    c0 = shot.flight(g).position_unit(np.array([shot.launch_us - 1000.0]))[0]
    view = -c0 / np.linalg.norm(c0)
    # The point of the band that is farthest from the other bands goes to the middle.
    n = normals[band]
    e1 = np.cross(n, [1.0, 0.0, 0.0] if abs(n[0]) < 0.9 else [0.0, 1.0, 0.0])
    e1 /= np.linalg.norm(e1)
    e2 = np.cross(n, e1)
    t = np.linspace(0.0, 2 * np.pi, 720, endpoint=False)
    circle = np.cos(t)[:, None] * e1 + np.sin(t)[:, None] * e2
    others = np.delete(normals, band, axis=0)
    p_ball = circle[np.argmin(np.abs(circle @ others.T).max(axis=1))]
    r_a = turn(p_ball, view)
    u = r_a @ n  # the band normal in the unit frame: perpendicular to the view
    r0 = r_a
    dark, centre, rig = render_at_rest(candidate_pattern("lines-3-mixed"), r0)
    beta = bands.half_widths_m[band] / BALL_RADIUS_M
    edges = np.array([np.cos(beta) * view + s * np.sin(beta) * u for s in (-1.0, 1.0)])
    e_xy = rig.project("a", centre + BALL_RADIUS_M * edges)
    expected = float(np.linalg.norm(e_xy[1] - e_xy[0]))
    # A profile of 3 times the width, along the image of u, with bilinear interpolation.
    mid = 0.5 * (e_xy[0] + e_xy[1])
    step_dir = (e_xy[1] - e_xy[0]) / expected
    s = np.arange(-1.5 * expected, 1.5 * expected, 0.05)
    px = mid[0] + s * step_dir[0]
    py = mid[1] + s * step_dir[1]
    ix, iy = np.floor(px).astype(int), np.floor(py).astype(int)
    fx, fy = px - ix, py - iy
    d = np.clip(dark, 0.0, 1.0)
    val = (
        d[iy, ix] * (1 - fx) * (1 - fy)
        + d[iy, ix + 1] * fx * (1 - fy)
        + d[iy + 1, ix] * (1 - fx) * fy
        + d[iy + 1, ix + 1] * fx * fy
    )
    measured = float(val.sum() * 0.05)
    assert expected > 3.0
    assert measured == pytest.approx(expected, rel=0.02)


# ---------------------------------------------------------------- the command


@pytest.mark.parametrize("name", ["dots", "line", "logo", *candidate_names()])
def test_the_command_accepts_the_kinds_and_the_candidates(name: str, tmp_path: Path) -> None:
    args = synth_cli.build_parser().parse_args(["session", str(tmp_path), "--marked-ball", name])
    pattern = synth_cli.scene_options(args).marked_ball
    if name in ("dots", "line", "logo"):
        assert pattern == BallPattern(name)  # type: ignore[arg-type]
    else:
        assert pattern == candidate_pattern(name)


def test_the_command_writes_the_truth_of_a_candidate(tmp_path: Path) -> None:
    args = ["session", str(tmp_path), "--shots", "1", "--scale", "0.25", "--marked-ball", "a1"]
    assert synth_cli.main(args) == 0
    (rec,) = sorted(tmp_path.glob("*/records/0001_shot"))
    pattern = read_truth(rec)["objects"]["marked_ball"]["pattern"]
    assert pattern["kind"] == "dotset" and pattern["name"] == "a1"
    assert len(pattern["dot_directions_ball"]) == 24
    with pytest.raises(SystemExit):
        synth_cli.build_parser().parse_args(["session", str(tmp_path), "--marked-ball", "dotset"])
