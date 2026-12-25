"""Tests of the measured spin of a marked ball (Vision 8, issues #103 and #104):
``flopshot.analysis.pattern``, ``flopshot.analysis.orientation`` and
``flopshot.analysis.spin`` without a rendered record. The tests with rendered records are in
``test_analysis_spin_records.py``.

The images of these tests come from a small Lambert render in this file (a sphere on the
optical axis of a camera without distortion, one light), not from the renderer of
``flopshot.synth``.
"""

from __future__ import annotations

import inspect
import json
import math
import threading
from pathlib import Path

import numpy as np
import pytest

from flopshot.analysis import orientation as ori
from flopshot.analysis import pattern as pattern_module
from flopshot.analysis import spin
from flopshot.analysis.calibration import CameraModel
from flopshot.analysis.geometry import rays_cam
from flopshot.analysis.pattern import (
    MarkPattern,
    load_pattern,
    mark_field,
    pattern_from_json,
)
from flopshot.analysis.spin import (
    SpinSettings,
    _select,
    axis_deg,
    fit_spin,
    image_check,
    is_marked,
    mean_rotation,
    rate_rpm,
    turn_candidates,
)
from flopshot.analysis.types import BALL_RADIUS_M, BallObservation, ClubObservation, FrameDetections

REPO = Path(__file__).resolve().parents[3]
JIG_FILE = REPO / "hardware" / "ball-marking-jig" / "dot-pattern-a1.json"
ANALYSIS_FILE = (
    REPO
    / "software"
    / "host"
    / "src"
    / "flopshot"
    / "analysis"
    / "patterns"
    / "dot-pattern-a1.json"
)

MODEL = CameraModel()
DIST_M = 0.5


def random_rotation(rng: np.random.Generator) -> np.ndarray:
    q = rng.normal(size=4)
    return ori.quat_to_matrix(q / np.linalg.norm(q))


def render(
    r_unit_ball: np.ndarray,
    pattern: MarkPattern | None = None,
    *,
    light: tuple[float, float, float] = (-0.3, -0.2, -1.0),
    level: float = 200.0,
    dist_m: float = DIST_M,
    noise: float = 2.0,
    seed: int = 0,
) -> tuple[np.ndarray, tuple[float, float, float]]:
    """A frame with one marked ball on the optical axis of ``MODEL`` (camera frame = unit
    frame) and its circle. Lambert light from the direction ``light`` (toward the light,
    camera frame), mark albedo 0.08, white 0.9."""
    pattern = pattern or load_pattern()
    h, w = MODEL.height_px, MODEL.width_px
    cx, cy = MODEL.cx_px, MODEL.cy_px
    alpha = math.asin(BALL_RADIUS_M / dist_m)
    r_px = MODEL.fx_px * math.tan(alpha)
    x0, x1 = int(cx - r_px - 3), int(cx + r_px + 4)
    y0, y1 = int(cy - r_px - 3), int(cy + r_px + 4)
    rows, cols = np.mgrid[y0:y1, x0:x1]
    rx, ry, rz = rays_cam(MODEL, cols.ravel().astype(float), rows.ravel().astype(float))
    ray = np.stack([rx, ry, rz], 1)
    centre = np.array([0.0, 0.0, dist_m])
    b = ray @ centre
    disc = b * b - (centre @ centre - BALL_RADIUS_M**2)
    hit = disc > 0
    s = b - np.sqrt(np.where(hit, disc, 0.0))
    n = (ray * s[:, None] - centre) / BALL_RADIUS_M
    lv = np.asarray(light, dtype=float)
    lv /= np.linalg.norm(lv)
    shade = np.clip(n @ lv, 0.0, None)
    albedo = np.where(pattern.marked(n @ r_unit_ball), 0.08, 0.9)
    grey = np.where(hit, level * shade * albedo, 0.0) + 8.0
    rng = np.random.default_rng(seed)
    grey = grey + rng.normal(0.0, noise, grey.shape)
    img = np.full((h, w), 8, dtype=np.uint8)
    img[y0:y1, x0:x1] = np.clip(np.round(grey), 0, 255).reshape(rows.shape).astype(np.uint8)
    return img, (cx, cy, r_px)


# ---------------------------------------------------------------- the pattern


def test_the_copy_in_the_analysis_package_is_equal_to_the_file_of_the_jig() -> None:
    jig = JIG_FILE.read_bytes().replace(b"\r\n", b"\n")
    copy = ANALYSIS_FILE.read_bytes().replace(b"\r\n", b"\n")
    assert copy == jig


def test_a1_has_the_dots_of_the_file() -> None:
    p = load_pattern("a1")
    data = json.loads(JIG_FILE.read_text(encoding="utf-8"))
    assert len(p.dot_directions) == len(data["dots"]) == 24
    sizes = sorted(p.dot_radii_m)
    assert sizes[0] == pytest.approx(0.00175) and sizes[-1] == pytest.approx(0.00275)
    assert not p.band_normals


def test_marked_agrees_with_the_pattern_of_the_renderer() -> None:
    from flopshot.synth.objects.marked import candidate_pattern

    synth = candidate_pattern("a1")
    p = load_pattern()
    rng = np.random.default_rng(1)
    d = rng.normal(size=(20000, 3))
    d /= np.linalg.norm(d, axis=1)[:, None]
    # The renderer pattern has R0 = I: its ball frame is the frame of the file.
    assert np.array_equal(p.marked(d), synth.marked(d, BALL_RADIUS_M))


def test_a_pattern_with_bands_and_the_refusals() -> None:
    text = json.dumps({"bands": [{"normal": [0, 0, 2], "width_mm": 4.0}]})
    p = pattern_from_json(text, "band")
    assert p.marked(np.array([[1.0, 0.0, 0.0]]))[0]
    assert not p.marked(np.array([[0.0, 0.0, 1.0]]))[0]
    with pytest.raises(ValueError):
        MarkPattern("none")
    with pytest.raises(ValueError):
        MarkPattern("bad", ((1.0, 1.0, 0.0),), (0.002,))
    with pytest.raises(ValueError):
        MarkPattern("bad", ((1.0, 0.0, 0.0),), (0.05,))
    with pytest.raises(KeyError):
        load_pattern("zz")


@pytest.mark.parametrize("sigma", [8.0, 2.0, 0.6])
def test_the_mark_field_is_the_blurred_pattern(sigma: float) -> None:
    p = load_pattern()
    f = mark_field(p, sigma)
    rng = np.random.default_rng(2)
    d = rng.normal(size=(40000, 3))
    d /= np.linalg.norm(d, axis=1)[:, None]
    m = f.lookup(d)
    assert np.all((m >= -1e-6) & (m <= 1.0 + 1e-6))
    # The mean of the field is the marked share of the sphere (the blur keeps the area).
    assert float(np.mean(m)) == pytest.approx(float(np.mean(p.marked(d))), abs=0.004)
    if sigma <= 0.6:
        # Far from the edges of the dots, the fine field is the pattern.
        cos_d = d @ np.asarray(p.dot_directions).T
        ang = np.degrees(np.arccos(np.clip(cos_d, -1, 1)))
        rad = np.degrees(np.asarray(p.dot_radii_m) / BALL_RADIUS_M)
        inside = np.any(ang < rad - 3 * sigma, axis=1)
        outside = np.all(ang > rad + 3 * sigma, axis=1)
        assert np.all(m[inside] > 0.95) and np.all(m[outside] < 0.05)


# ---------------------------------------------------------------- one image


@pytest.mark.parametrize("seed", [3, 4])
def test_the_global_search_finds_the_orientation(seed: int) -> None:
    rng = np.random.default_rng(seed)
    r = random_rotation(rng)
    img, circle = render(r, seed=seed)
    px = ori.image_pixels(img, circle, MODEL, np.eye(3))
    res = ori.search_global(ori.Levels(px, load_pattern()))
    assert ori.angle_deg(res.R_unit_ball, r) < 1.0
    assert res.score > 0.8
    assert ori.marks_in_view(px, load_pattern(), res.R_unit_ball, 15) >= 2


@pytest.mark.parametrize("npx", [37, 330, 1100, 2500])
def test_the_lookup_block_does_not_change_a_score(npx: int, monkeypatch) -> None:
    """Issue #306: ``scores`` does the field lookup in blocks of ``_LOOKUP_BLOCK`` values. The
    lookup is done for each value alone, thus each block size gives the same bits as one block
    for the full chunk (the matrix products keep the chunks of ``_CHUNK``)."""
    rng = np.random.default_rng(npx)
    n = rng.normal(size=(npx, 3))
    n /= np.linalg.norm(n, axis=1)[:, None]
    w = rng.random(npx)
    w /= w.sum()
    a = rng.random(npx)
    oc = w * (a - w @ a)
    level = ori.Level(
        n.astype(np.float32),
        w.astype(np.float32),
        oc.astype(np.float32),
        float(w @ (a - w @ a) ** 2),
        mark_field(load_pattern(), ori.SIGMA_COARSE_DEG),
    )
    grid = ori.so3_grid(ori.GRID_SIZE)
    sets = (grid, grid[:27], grid[rng.integers(0, ori.GRID_SIZE, 324)])
    monkeypatch.setattr(ori, "_LOOKUP_BLOCK", ori._CHUNK)  # one block for each chunk
    full = [ori.scores(level, rs) for rs in sets]
    for block in (1 << 12, 1 << 16):
        monkeypatch.setattr(ori, "_LOOKUP_BLOCK", block)
        for rs, ref in zip(sets, full, strict=True):
            assert np.array_equal(ori.scores(level, rs), ref)


@pytest.mark.parametrize("dist_m, stride", [(0.9, 1), (0.7, 2), (0.5, 2), (0.33, 3)])
def test_each_level_has_its_target_number_of_pixels(dist_m: float, stride: int) -> None:
    """Issue #324: the selection of a level is on the pixel grid of ``image_pixels`` (its step
    can be 2 or 3). One of ``every`` pixels is used, with the whole number ``every`` that gives
    the nearest count: the count is within a factor of ``sqrt(2)`` of the target (``every`` 1
    or 2), nearer for a larger ``every``. An image with fewer pixels gives all its pixels."""
    img, circle = render(np.eye(3), dist_m=dist_m)
    px = ori.image_pixels(img, circle, MODEL, np.eye(3))
    assert px.stride == stride
    n = px.n_unit.shape[0]
    levels = ori.Levels(px, load_pattern())
    targets = {8.0: 250.0, 4.0: 750.0, 2.0: 1500.0, 0.6: 2500.0}
    assert tuple(targets) == ori.SIGMAS_DEG
    counts = {sigma: levels.get(sigma).n_unit.shape[0] for sigma in targets}
    for sigma, target in targets.items():
        if n <= target:
            assert counts[sigma] == n
        else:
            assert target / 1.45 <= counts[sigma] <= 1.45 * target
    assert n > 3 * targets[8.0]
    assert counts[8.0] == pytest.approx(targets[8.0], rel=0.2)
    assert counts[8.0] < counts[4.0] <= counts[2.0] <= counts[0.6]


@pytest.mark.parametrize("stride", [1, 2, 3])
def test_the_pixels_of_a_level_are_a_regular_selection(stride: int) -> None:
    """On a full square of the grid: the share is 1 / ``every``, the selection is the same for
    each step of the grid, and the selected pixels are not close together: the smallest squared
    distance of two of them is 0.6 x ``every`` or more (a square lattice of the same density has
    ``every``). The test permits a selection that is not the most even one."""
    rows, cols = (v.ravel() * stride for v in np.mgrid[0:60, 0:60])
    one = np.ones(rows.size)
    px = ori.Pixels(np.zeros((rows.size, 3)), one, one, rows, cols, 50.0, 0.0, 0.0, stride)
    for every in range(1, 13):
        sel = ori._level_pixels(px, rows.size / every)
        assert np.sum(sel) == pytest.approx(rows.size / every, rel=0.03)
        i, j = rows[sel] // stride, cols[sel] // stride
        d2 = (i - i[:, None]) ** 2 + (j - j[:, None]) ** 2
        # The smallest distance of a lattice of this density is sqrt(every) (square) or
        # 1.07 sqrt(every) (hexagonal, the largest possible). Whole coordinates and the form
        # "(row + a * column) % every" give less: the limit is 0.6 (every = 3 has 2 of 3).
        assert np.min(d2[d2 > 0]) >= 0.6 * every


def test_a_very_small_target_gives_one_of_every_max_pixels(monkeypatch) -> None:
    """The step of a level has a limit (``EVERY_MAX``): the search of the lattice factor is slow
    for a large step. The targets of the module do not reach the limit."""
    rows, cols = (v.ravel() for v in np.mgrid[0:64, 0:64])
    one = np.ones(rows.size)
    px = ori.Pixels(np.zeros((rows.size, 3)), one, one, rows, cols, 50.0, 0.0, 0.0, 1)
    asked = []
    lattice = ori._lattice

    def checked(every: int) -> int:
        assert every <= ori.EVERY_MAX  # before the slow search, thus a fault does not hang
        asked.append(every)
        return lattice(every)

    monkeypatch.setattr(ori, "_lattice", checked)
    for target in (rows.size / ori.EVERY_MAX, 30.0, 1.0, 0.0, -5.0):
        sel = ori._level_pixels(px, target)
        assert np.sum(sel) == pytest.approx(rows.size / ori.EVERY_MAX, rel=0.03)
    assert asked == [ori.EVERY_MAX] * 5
    # The largest step of the module: the most pixels of ``image_pixels``, the coarse target.
    max_pixels = inspect.signature(ori.image_pixels).parameters["max_pixels"].default
    assert max_pixels / ori.COARSE_PIXELS < ori.EVERY_MAX / 2


def test_the_local_search_from_a_start_8_degrees_away() -> None:
    rng = np.random.default_rng(5)
    r = random_rotation(rng)
    img, circle = render(r, seed=5)
    px = ori.image_pixels(img, circle, MODEL, np.eye(3))
    start = ori.rotvec_to_matrix(np.radians(8.0) * np.array([0.6, -0.48, 0.64])) @ r
    res = ori.search_local(ori.Levels(px, load_pattern()), start)
    assert ori.angle_deg(res.R_unit_ball, r) < 1.0


def test_the_light_comes_from_the_image() -> None:
    """A light from another direction and another level: the light fit adapts."""
    rng = np.random.default_rng(6)
    r = random_rotation(rng)
    img, circle = render(r, light=(0.4, 0.1, -1.0), level=120.0, seed=6)
    px = ori.image_pixels(img, circle, MODEL, np.eye(3))
    assert px.light_rms < 0.1
    res = ori.search_global(ori.Levels(px, load_pattern()))
    assert ori.angle_deg(res.R_unit_ball, r) < 1.0


def test_a_saturated_ball_image_gives_no_pixels() -> None:
    img, circle = render(np.eye(3), level=600.0)
    with pytest.raises(ori.NoPixels) as exc:
        ori.image_pixels(img, circle, MODEL, np.eye(3))
    assert exc.value.reason == "saturated"


def test_a_dark_ball_image_gives_no_pixels() -> None:
    img, circle = render(np.eye(3), level=2.0, noise=0.0)
    with pytest.raises(ori.NoPixels) as exc:
        ori.image_pixels(img, circle, MODEL, np.eye(3))
    assert exc.value.reason == "no_light"


def test_too_few_marks_in_view() -> None:
    """A pattern of one dot, turned away from the camera: no mark in view."""
    one = MarkPattern("one", ((0.0, 0.0, 1.0),), (0.003,))
    img, circle = render(np.eye(3), one)
    px = ori.image_pixels(img, circle, MODEL, np.eye(3))
    # The camera looks along +Z: the visible half has normals with z < 0.
    assert ori.marks_in_view(px, one, np.eye(3), 15) == 0
    flip = ori.rotvec_to_matrix(np.array([math.pi, 0.0, 0.0]))
    assert ori.marks_in_view(px, one, flip, 15) == 1


def test_rotation_helpers() -> None:
    rng = np.random.default_rng(7)
    for _ in range(20):
        r = random_rotation(rng)
        v = ori.matrix_to_rotvec(r)
        assert np.allclose(ori.rotvec_to_matrix(v), r, atol=1e-9)
        q = ori.matrix_to_quat(r)
        assert q[0] >= 0.0
        assert np.allclose(ori.quat_to_matrix(np.array(q)), r, atol=1e-9)
    # Near 180 degrees.
    r = ori.rotvec_to_matrix(np.array([0.0, math.pi - 1e-7, 0.0]))
    assert np.linalg.norm(ori.matrix_to_rotvec(r)) == pytest.approx(math.pi, abs=1e-6)


# ---------------------------------------------------------------- the checks of an image


def _obs(x: float = 400.0, y: float = 300.0, r: float = 50.0, **kw: object) -> BallObservation:
    values: dict = dict(
        camera="a",
        frame=0,
        x=x,
        y=y,
        r=r,
        confidence=1.0,
        centre_sigma_px=0.05,
        r_sigma_px=0.05,
        brightness=100.0,
        saturated_fraction=0.0,
        arc_deg=360.0,
        merged=False,
    )
    values.update(kw)
    return BallObservation(**values)


def _frame(balls=(), clubs=()) -> FrameDetections:
    return FrameDetections("a", 0, "ok", tuple(balls), tuple(clubs), 10.0, "classic", "1.9.0")


def _club(x0: float, y0: float, x1: float, y1: float, conf: float = 0.9) -> ClubObservation:
    return ClubObservation("a", 0, (x0 + x1) / 2, (y0 + y1) / 2, x0, y0, x1, y1, conf)


def test_image_check_reasons() -> None:
    st = SpinSettings()
    size = (1280, 800)
    o = _obs()
    assert image_check(o, _frame([o]), size, st) is None
    assert image_check(_obs(saturated_fraction=0.2), None, size, st) == "saturated"
    assert image_check(_obs(x=30.0), None, size, st) == "edge"
    assert image_check(_obs(y=780.0), None, size, st) == "edge"
    assert image_check(_obs(merged=True), None, size, st) == "touches"
    other = _obs(x=400.0 + 101.0)
    assert image_check(o, _frame([o, other]), size, st) == "touches"
    far = _obs(x=400.0 + 110.0)
    assert image_check(o, _frame([o, far]), size, st) is None
    club = _club(445.0, 250.0, 520.0, 320.0)
    assert image_check(o, _frame([o], [club]), size, st) == "club"
    weak = _club(445.0, 250.0, 520.0, 320.0, conf=0.1)
    assert image_check(o, _frame([o], [weak]), size, st) is None
    away = _club(460.0, 250.0, 520.0, 320.0)
    assert image_check(o, _frame([o], [away]), size, st) is None


def test_is_marked() -> None:
    assert is_marked("marked") and is_marked("radar-marked")
    assert not is_marked("normal") and not is_marked("radar") and not is_marked(None)


# ---------------------------------------------------------------- the fit


def _track(
    omega: np.ndarray, times_us: list[float], rng: np.random.Generator, sigma_deg: float = 0.7
) -> tuple[list[np.ndarray], list[float], list[int]]:
    """Two cameras: noisy orientations at each time."""
    r0 = random_rotation(rng)
    rs, ts, fl = [], [], []
    for k, t in enumerate(times_us):
        for _cam in range(2):
            noise = rng.normal(size=3) * math.radians(sigma_deg)
            rs.append(ori.rotvec_to_matrix(noise) @ ori.rotvec_to_matrix(omega * t * 1e-6) @ r0)
            ts.append(t * 1e-6)
            fl.append(k)
    return rs, ts, fl


def _rpm(w: np.ndarray) -> float:
    return float(np.linalg.norm(w)) * 60.0 / (2.0 * math.pi)


def test_the_fit_uses_the_real_times_of_unequal_flashes() -> None:
    rng = np.random.default_rng(8)
    w = np.array([-0.2, 1.0, 0.1])
    w = w / np.linalg.norm(w) * 9000.0 * 2 * math.pi / 60
    # A long time between the flashes (issues #98, #286): 9000 RPM turn the ball 189 degrees
    # in 3500 us, thus the rotation of two flashes has more than one candidate.
    times = [0.0, 3500.0, 6200.0, 9900.0, 12400.0, 16000.0]
    rs, ts, fl = _track(w, times, rng)
    st = SpinSettings()
    cands = turn_candidates(ori.matrix_to_rotvec(rs[2] @ rs[0].T), ts[2] - ts[0], 16000.0)
    fits = [f for f in (fit_spin(rs, ts, fl, c, st) for c in cands) if f is not None]
    best = min(fits, key=lambda f: f.chi2)
    assert _rpm(best.omega) == pytest.approx(9000.0, rel=0.01)
    # Unequal times exclude the other numbers of turns.
    others = [f for f in fits if f is not best]
    assert all(f.chi2 > best.chi2 + st.turns_chi2_margin for f in others)
    assert len(cands) >= 2


def test_equal_times_cannot_tell_the_turns() -> None:
    rng = np.random.default_rng(9)
    w = np.array([0.0, 1.0, 0.0]) * 9000.0 * 2 * math.pi / 60
    times = [i * 3500.0 for i in range(6)]
    rs, ts, fl = _track(w, times, rng)
    st = SpinSettings()
    cands = turn_candidates(ori.matrix_to_rotvec(rs[2] @ rs[0].T), ts[2] - ts[0], 16000.0)
    fits = [f for f in (fit_spin(rs, ts, fl, c, st) for c in cands) if f is not None]
    best = min(fits, key=lambda f: f.chi2)
    near = [f for f in fits if f.chi2 <= best.chi2 + st.turns_chi2_margin]
    assert len(near) >= 2  # thus the model must select
    rates = sorted(_rpm(f.omega) for f in near)
    assert any(abs(r - 9000.0) < 100.0 for r in rates)


def test_one_gross_orientation_error_does_not_spoil_the_spin() -> None:
    rng = np.random.default_rng(10)
    w = np.array([0.1, 1.0, -0.05])
    w = w / np.linalg.norm(w) * 2200.0 * 2 * math.pi / 60
    times = [i * 1750.0 for i in range(6)]
    rs, ts, fl = _track(w, times, rng)
    rs[5] = ori.rotvec_to_matrix(np.radians(35.0) * np.array([0.0, 0.6, 0.8])) @ rs[5]
    st = SpinSettings()
    fit = fit_spin(rs, ts, fl, w * 1.05, st)
    assert fit is not None
    assert 5 not in fit.used and len(fit.used) == len(rs) - 1
    assert _rpm(fit.omega) == pytest.approx(2200.0, rel=0.03)
    ang = math.degrees(
        math.acos(float(fit.omega @ w) / (np.linalg.norm(fit.omega) * np.linalg.norm(w)))
    )
    assert ang < 1.5
    # Without the rejection, the error is larger.
    bad = fit_spin(rs, ts, fl, w * 1.05, st, reject=False)
    assert bad is not None
    assert np.linalg.norm(bad.omega - w) > 2.0 * np.linalg.norm(fit.omega - w)


def test_the_uncertainty_follows_the_scatter() -> None:
    """A larger scatter of the orientations than ``orientation_sigma_deg`` makes the
    uncertainty larger (``max(1, chi2 / dof)``)."""
    w = np.array([0.0, 1.0, 0.0]) * 6000.0 * 2 * math.pi / 60
    times = [i * 1750.0 for i in range(6)]
    st = SpinSettings()
    small = fit_spin(*_track(w, times, np.random.default_rng(11), 0.3), w, st)
    large = fit_spin(*_track(w, times, np.random.default_rng(11), 3.0), w, st)
    assert small is not None and large is not None
    assert np.trace(large.omega_cov) > 4.0 * np.trace(small.omega_cov)


def test_too_few_images_give_no_fit() -> None:
    w = np.array([0.0, 600.0, 0.0])
    rs, ts, fl = _track(w, [0.0], np.random.default_rng(12))
    assert fit_spin(rs, ts, fl, w, SpinSettings()) is None


def test_turn_candidates() -> None:
    v = np.array([0.0, math.radians(100.0), 0.0])
    dt = 1750e-6
    c = turn_candidates(v, dt, 16000.0)
    rates = sorted(_rpm(w) for w in c)
    # 100 degrees in 1750 us is 9524 RPM; the opposite sense is 260 degrees: 24 762 RPM.
    assert rates[0] == pytest.approx(100.0 / 360.0 / dt * 60.0)
    assert all(r <= 16000.0 for r in rates)


def test_no_candidate_near_180_degrees_at_1750_us() -> None:
    """A rotation of 168 to 180 degrees in 1750 us needs more than 16 000 RPM in each sense:
    no candidate (finding 1 of the review of #303; ``measure_spin`` then gives the reason
    ``rate_too_high``)."""
    dt = 1750e-6
    for deg, count in ((160.0, 1), (167.0, 1), (168.0, 0), (175.0, 0), (179.9, 0)):
        v = np.array([0.0, math.radians(deg), 0.0])
        assert len(turn_candidates(v, dt, 16000.0)) == count


def test_the_model_selects_the_turns_and_refuses_a_top_spin() -> None:
    # 3500 us between two flashes. A back spin of 8000 RPM turns 168 degrees; the opposite
    # sense (a top spin) of 192 degrees is 9143 RPM: both are near a model rate of 8500 RPM.
    u = np.array([1.0, 0.0, 0.0])
    back = np.array([0.0, -1.0, 0.0])
    dt = 3500e-6
    w_true = back * 8000.0 * 2 * math.pi / 60
    cands = turn_candidates(w_true * dt, dt, 16000.0)
    assert len(cands) == 2
    rates = sorted(_rpm(w) for w in cands)
    assert abs(rates[1] - 8500.0) < abs(rates[0] - 8500.0) + 200.0  # rates alone hardly decide
    chosen = _select(cands, 8500.0, u, back)
    assert np.allclose(chosen, w_true)
    # A model rate nearer to the top spin rate still gives the back spin.
    assert np.allclose(_select(cands, 9100.0, u, back), w_true)
    # Without the direction of the back spin: the nearest rate; without a model: the smallest.
    assert _rpm(_select(cands, 9100.0, u, None)) == pytest.approx(rates[1])
    assert _rpm(_select(cands, None, u, back)) == pytest.approx(rates[0])


def test_rate_and_axis_of_the_definitions() -> None:
    u = np.array([1.0, 0.0, 0.0])
    w = np.array([0.0, -1.0, 0.0]) * 3000.0 * 2 * math.pi / 60  # back spin along b = u x Z
    assert rate_rpm(w, u) == pytest.approx(3000.0)
    assert axis_deg(w, u) == pytest.approx(0.0, abs=1e-9)
    tilt = np.array([0.0, -math.cos(math.radians(10)), math.sin(math.radians(10))]) * 300.0
    assert axis_deg(tilt, u) == pytest.approx(10.0)
    # The spin about the direction of the ball is not in the rate.
    assert rate_rpm(w + np.array([50.0, 0.0, 0.0]), u) == pytest.approx(3000.0)


def test_mean_rotation() -> None:
    rng = np.random.default_rng(13)
    r = random_rotation(rng)
    rs = [ori.rotvec_to_matrix(rng.normal(size=3) * 0.01) @ r for _ in range(10)]
    assert ori.angle_deg(mean_rotation(rs), r) < 0.5


# ---------------------------------------------------------------- the warm-up (issue #306)


def _new_pattern(seed: int) -> MarkPattern:
    """A pattern that no other test uses: the caches of the process do not have its data."""
    rng = np.random.default_rng(seed)
    d = rng.normal(size=(16, 3))
    d /= np.linalg.norm(d, axis=1)[:, None]
    return MarkPattern(
        f"warm-up-{seed}", tuple(tuple(float(v) for v in row) for row in d), (0.0045,) * 16
    )


def test_the_warm_up_makes_each_mark_field_once_also_from_more_threads(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[float] = []
    real = pattern_module._cube_tables

    def counted(p: MarkPattern, sigma: float, radius: float) -> np.ndarray:
        calls.append(sigma)
        return real(p, sigma, radius)

    monkeypatch.setattr(pattern_module, "_cube_tables", counted)
    pat = _new_pattern(1)
    threads = [threading.Thread(target=spin.warm_up, args=(pat,)) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60.0)
    assert sorted(calls) == sorted(ori.SIGMAS_DEG)
    spin.warm_up(pat)  # the data is in the caches: nothing is made again
    assert sorted(calls) == sorted(ori.SIGMAS_DEG)
    misses = ori.so3_grid.cache_info().misses
    ori.so3_grid(ori.GRID_SIZE)
    assert ori.so3_grid.cache_info().misses == misses


def test_the_warm_up_makes_the_data_again_after_an_eviction_from_the_cache(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``warm_up`` does not remember "done" itself (issue #306, finding F6 of pull request
    #322): data that an LRU cache removed is made again by the next call."""
    calls: list[float] = []
    real = pattern_module._cube_tables

    def counted(p: MarkPattern, sigma: float, radius: float) -> np.ndarray:
        calls.append(sigma)
        return real(p, sigma, radius)

    monkeypatch.setattr(pattern_module, "_cube_tables", counted)
    pat = _new_pattern(3)
    spin.warm_up(pat)
    assert sorted(calls) == sorted(ori.SIGMAS_DEG)
    pattern_module.mark_field.cache_clear()  # as an eviction of the fields of this pattern
    spin.warm_up(pat)
    assert sorted(calls) == sorted(ori.SIGMAS_DEG * 2)


def test_after_the_warm_up_the_searches_make_no_mark_field_and_no_grid(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The structure of "the first marked shot is not slower than the later shots": after the
    warm-up, the searches of a first image use only the data of the warm-up."""
    pat = _new_pattern(2)
    assert spin.warm_up(pat) > 0.0

    def fail(*_args: object) -> None:
        raise AssertionError("a mark field was made after the warm-up")

    monkeypatch.setattr(pattern_module, "_cube_tables", fail)
    misses = ori.so3_grid.cache_info().misses
    r = random_rotation(np.random.default_rng(14))
    img, circle = render(r, pat, seed=14)
    px = ori.image_pixels(img, circle, MODEL, np.eye(3))
    levels = ori.Levels(px, pat)
    res = ori.search_global(levels)
    ori.search_local(ori.Levels(px, pat), res.R_unit_ball)
    assert ori.so3_grid.cache_info().misses == misses
