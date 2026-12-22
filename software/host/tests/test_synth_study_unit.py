"""Tests of the study steps for one fixed unit (``flopshot.synth.study.unit``, issue #218):
the measured unit of the owner, with a lens with distortion for each camera and cameras that
are not symmetric.

- The geometry of the study with a lens with distortion: the Jacobian, the triangulation, the
  correction of the sphere image and the rule of the full ball in an image.
- ``--unit design`` gives the numbers of the design path (the same seeds).
- The design path still gives the committed design tables (the tables that do not need the
  renderer).
- ``--unit measured --quick`` writes the tables, and the files are the same from the cache and
  with more than one process.
"""

from __future__ import annotations

import csv
import math
from pathlib import Path

import numpy as np
import pytest

from flopshot.synth.arrangement import common_view_x, full_ball_in_image, place, strobe_position
from flopshot.synth.camera import CAMERAS
from flopshot.synth.constants import BALL_RADIUS_M, IMAGE_HEIGHT_PX, IMAGE_WIDTH_PX
from flopshot.synth.measured import measured_rig, measured_unit
from flopshot.synth.projection import outline_points, project_ball
from flopshot.synth.study import fixture as fx
from flopshot.synth.study import rendered, run, stereo, unit
from flopshot.synth.study.__main__ import main
from flopshot.synth.study.montecarlo import SHOT_CLASSES, simulate
from flopshot.synth.study.tables import _fmt

#: The committed design tables of the study.
DESIGN_TABLES = Path(__file__).resolve().parents[2] / "docs" / "camera-geometry-study"


def _csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def _text(value: object) -> str:
    """A value as ``Table.write_csv`` writes it."""
    return _fmt(value, ".6g")


def _points_in_view(rig, n: int = 40) -> np.ndarray:
    """Points of the unit frame in front of the two cameras, over the two images."""
    rng = np.random.default_rng(218)
    out = []
    while len(out) < n:
        p = np.array([rng.uniform(-0.25, 0.5), rng.uniform(-0.2, 0.2), rng.uniform(0.45, 0.8)])
        ok = True
        for cam in CAMERAS:
            uv = rig.project(cam, p[None])[0]
            ok &= 20 < uv[0] < 1260 and 20 < uv[1] < 780
        if ok:
            out.append(p)
    return np.array(out)


# ----------------------------------------------------------------- geometry with distortion


@pytest.mark.parametrize("cam", CAMERAS)
def test_the_jacobian_with_distortion_agrees_with_numerical_derivatives(cam: str) -> None:
    rig = measured_rig()
    p = _points_in_view(rig)
    j = stereo.projection_jacobian(rig, cam, p)
    h = 1e-6
    for i in range(3):
        dp = np.zeros(3)
        dp[i] = h
        num = (stereo.project(rig, cam, p + dp) - stereo.project(rig, cam, p - dp)) / (2 * h)
        assert j[:, :, i] == pytest.approx(num, rel=1e-6, abs=1e-4)


def test_the_jacobian_without_distortion_is_the_pinhole() -> None:
    rig = place(unit.DESIGN_ARRANGEMENT, 0.6).rig
    p = _points_in_view(rig)
    j = stereo.projection_jacobian(rig, "b", p)
    h = 1e-6
    for i in range(3):
        dp = np.zeros(3)
        dp[i] = h
        num = (stereo.project(rig, "b", p + dp) - stereo.project(rig, "b", p - dp)) / (2 * h)
        assert j[:, :, i] == pytest.approx(num, rel=1e-6, abs=1e-4)


def test_the_triangulation_is_exact_on_the_measured_rig_without_noise() -> None:
    rig = measured_rig()
    p = _points_in_view(rig)
    est = stereo.triangulate(rig, stereo.project(rig, "a", p), stereo.project(rig, "b", p))
    assert est == pytest.approx(p, abs=1e-9)
    # The covariance of a position is finite and its largest part is the depth (camera z).
    cov = stereo.position_cov(rig, p, 0.25)
    assert np.all(np.isfinite(cov))
    assert np.all(cov[:, 2, 2] > cov[:, 0, 0])


@pytest.mark.parametrize("cam", CAMERAS)
def test_the_sphere_correction_with_distortion_gives_the_image_of_the_centre(cam: str) -> None:
    rig = measured_rig()
    worst = 0.0
    offset = 0.0
    for p in _points_in_view(rig):
        pr = project_ball(rig, cam, p)
        tc = rendered.true_circle(pr, rig.model(cam))
        assert (tc.x_px, tc.y_px, tc.r_px) == (pr.outline_x_px, pr.outline_y_px, pr.outline_r_px)
        x, y = stereo.sphere_corrected_centre(rig, cam, tc.x_px, tc.y_px, tc.r_px)
        worst = max(worst, math.hypot(float(x) - pr.x_px, float(y) - pr.y_px))
        offset = max(offset, math.hypot(tc.x_px - pr.x_px, tc.y_px - pr.y_px))
    assert worst < 0.002
    # The correction is not zero: the circle centre is not the image of the centre.
    assert offset > 0.05
    # Arrays keep their shape.
    xs, ys = stereo.sphere_corrected_centre(
        rig, cam, np.array([400.0, 700.0]), np.array([300.0, 420.0]), np.array([45.0, 45.0])
    )
    assert xs.shape == (2,) and ys.shape == (2,)


def test_the_true_circle_without_distortion_is_the_ellipse() -> None:
    rig = place(unit.DESIGN_ARRANGEMENT, 0.6).rig
    pr = project_ball(rig, "a", np.array([0.1, 0.02, 0.6]))
    tc = rendered.true_circle(pr, rig.model("a"))
    assert (tc.x_px, tc.y_px, tc.r_px) == (pr.ellipse.x_px, pr.ellipse.y_px, pr.nominal_r_px)


def test_full_ball_in_image_follows_the_true_outline_with_distortion() -> None:
    rig = measured_rig()
    rng = np.random.default_rng(7)
    p = np.stack(
        [rng.uniform(-0.45, 0.45, 600), rng.uniform(-0.3, 0.3, 600), rng.uniform(0.45, 0.8, 600)],
        axis=1,
    )
    for cam in CAMERAS:
        m = rig.model(cam)
        got = full_ball_in_image(m, p)
        assert 100 < int(got.sum()) < 500
        checked = 0
        for pc, g in zip(p, got, strict=True):
            pts = outline_points(m, pc, n=256)
            margin = min(
                pts[:, 0].min() + 0.5,
                m.width_px - 0.5 - pts[:, 0].max(),
                pts[:, 1].min() + 0.5,
                m.height_px - 0.5 - pts[:, 1].max(),
            )
            if abs(margin) > 0.3:  # not at the limit of the rule
                assert bool(g) == (margin > 0), (cam, pc, margin)
                checked += 1
        assert checked > 550
    # Behind the camera or too near: not in the image.
    assert not full_ball_in_image(
        rig.model("a"), np.array([[0.0, 0.0, -0.5], [0.0, 0.0, 0.01]])
    ).any()


def test_full_ball_in_image_without_distortion_is_the_margin_rule() -> None:
    p = place(unit.DESIGN_ARRANGEMENT, 0.5)
    xs = np.linspace(-1.5, 1.5, 6001)
    pts = np.stack([xs, np.zeros_like(xs), np.full_like(xs, 0.030)], axis=1)
    pu = p.geometry.fixture_to_unit(pts)
    ok = np.ones(xs.size, dtype=bool)
    for cam in CAMERAS:
        ok &= full_ball_in_image(p.rig.model(cam), p.rig.to_cam(cam, pu))
    idx = np.nonzero(ok)[0]
    assert (float(xs[idx[0]]), float(xs[idx[-1]])) == common_view_x(p.rig, p.geometry)


def test_the_monte_carlo_of_the_measured_unit_agrees_with_its_linear_model() -> None:
    """As ``test_monte_carlo_agrees_with_the_linear_model`` of the design: the errors of the
    Monte Carlo divided by the linear uncertainty (which uses the Jacobian with distortion)
    have a standard deviation of 1."""
    p = unit.get_unit("measured").placement(0.6)
    r = simulate(p, unit.PLANS[1], SHOT_CLASSES[1], 0.25, trials=4000)
    assert r.valid == r.trials
    assert r.speed_norm_std == pytest.approx(1.0, abs=0.08)
    assert r.hla_norm_std == pytest.approx(1.0, abs=0.08)
    assert abs(r.hla_mean_deg) < 0.02 and abs(r.speed_mean_pct) < 0.02
    # The seed has the label of the unit: the same numbers each time.
    assert simulate(p, unit.PLANS[1], SHOT_CLASSES[1], 0.25, trials=4000) == r


def test_a_circle_fit_without_a_sector_has_a_bias_from_the_shape_of_the_outline() -> None:
    """Geometry only, no rendered image (camera-geometry-study.md section 9.6.3): the outline
    of a ball image is not a circle. A circle fit to the true outline without the sector of
    120 degrees around the down direction (the seat of a fixture ball, the tee) has a centre
    error against the true circle of the full outline. For the fixture ball ``B1`` at 0.5 m in
    camera B: more than 1 px down with the nominal lens (the ellipse of the pinhole is longer
    along the radius of the image) and more than 1 px up with the measured lens (its
    distortion makes the outline shorter along the radius). The fit to the full outline has
    no such error."""
    from flopshot.synth.study.estimator import geometric_circle, taubin_circle

    got = {}
    for name in unit.UNIT_NAMES:
        p = unit.get_unit(name).placement(0.5)
        model = p.rig.model("b")
        pu = p.geometry.fixture_to_unit(fx.design_balls()["B1"])
        tc = rendered.true_circle(project_ball(p.rig, "b", pu), model)
        pts = outline_points(model, p.rig.to_cam("b", pu)[0], n=256)
        angle = np.degrees(np.arctan2(pts[:, 1] - tc.y_px, pts[:, 0] - tc.x_px))
        keep = np.abs((angle - 90.0 + 180.0) % 360.0 - 180.0) > 60.0  # down is +y of the image
        arc = pts[keep]
        with np.errstate(divide="ignore"):  # a residual of exactly 0 in the Huber weight
            _x, y, _r, _ = geometric_circle(arc, np.ones(len(arc)), taubin_circle(arc))
            xf, yf, rf, _ = geometric_circle(pts, np.ones(len(pts)), taubin_circle(pts))
        assert (xf, yf, rf) == pytest.approx((tc.x_px, tc.y_px, tc.r_px), abs=0.05)
        got[name] = y - tc.y_px
    assert got["design"] == pytest.approx(1.53, abs=0.1)
    assert got["measured"] == pytest.approx(-1.12, abs=0.1)


# ----------------------------------------------------------------- the units


def test_the_measured_unit_has_the_placement_of_the_shot_set_profiles() -> None:
    u = unit.get_unit("measured")
    for d in (0.5, 0.7):
        p = u.placement(d)
        _rig, geom = measured_unit(d)
        assert p.geometry.R_unit_fixture == pytest.approx(geom.R_unit_fixture, abs=1e-12)
        assert p.geometry.t_unit_fixture == pytest.approx(geom.t_unit_fixture, abs=1e-12)
        assert np.linalg.norm(p.geometry.t_unit_fixture) == pytest.approx(d, abs=1e-9)
        # The left edge of the view of the placement rule is 0.08 m behind the tee.
        assert common_view_x(p.rig, p.geometry)[0] == pytest.approx(-0.080, abs=0.001)
        # Up is the fixture Z axis; the cameras are almost level.
        assert p.up_unit_m is not None
        assert p.up_unit_m == pytest.approx([0.0, -1.0, 0.0], abs=0.02)
        assert p.cam_b_fixture_m[0] - p.cam_a_fixture_m[0] == pytest.approx(u.baseline_m, abs=1e-5)
    assert u.label == "measured"
    turn_a, turn_b = unit.camera_turns_deg(u.rig)
    assert turn_a == pytest.approx(11.66, abs=0.01)
    assert turn_b == pytest.approx(10.73, abs=0.01)
    lo, hi = unit.corner_distortion_px(u.rig, "a")
    assert lo == pytest.approx(73, abs=1) and hi == pytest.approx(138, abs=1)


def test_the_design_unit_is_the_arrangement_of_the_owner() -> None:
    u = unit.get_unit("design")
    assert u.arrangement == run.OWNER_ARRANGEMENT == unit.DESIGN_ARRANGEMENT
    assert u.label == "b250-toed"
    assert u.placement(0.6) is not None
    assert u.placement(0.6).up_unit_m is None
    assert unit.camera_turns_deg(u.rig) == pytest.approx([11.77, 11.77], abs=0.005)
    assert unit.corner_distortion_px(u.rig, "b") == pytest.approx((0.0, 0.0), abs=1e-9)
    assert unit.unit_psf_px(u, 0.7, 0.58) == unit.lens_blur.psf_sigma_px(0.7, 0.58, 2.0)
    # The constants of the unit steps are those of the design path.
    for name in (
        "TARGET_SPEED_PCT",
        "TARGET_VLA_DEG",
        "TARGET_HLA_DEG",
        "SELECT_MARGIN",
        "DESIGN_SIGMA_C",
        "AIM_SIGMA_DEG",
        "LEVEL_SIGMA_DEG",
    ):
        assert getattr(unit, name) == getattr(run, name), name


def test_the_strobe_of_the_measured_unit_is_above_and_below_the_centre_of_the_baseline() -> None:
    """The measured unit is not an ``Arrangement``: its up direction is not -y of camera A
    (the difference is 0.6 degree). ``strobe_position`` must use the up direction of the
    placement: in the fixture frame the strobe is 0.05 m above (``centre``) and 0.10 m below
    (``enclosure``) the centre of the baseline, also for a unit that is not at its nominal
    place."""
    u = unit.get_unit("measured")
    for p in (u.placement(0.5), u.placement(0.7), u.placement(0.6, height_m=0.15, shift_m=0.05)):
        assert p.up_unit_m is not None
        # -y of camera A is not the up direction: the wrong direction moves the strobe 0.5 mm.
        assert np.linalg.norm(p.up_unit_m - np.array([0.0, -1.0, 0.0])) > 0.005
        mid = 0.5 * (p.cam_a_fixture_m + p.cam_b_fixture_m)
        for mode, dz in (("centre", 0.05), ("enclosure", -0.10)):
            pos = p.geometry.unit_to_fixture(strobe_position(p, mode))
            assert pos - mid == pytest.approx([0.0, 0.0, dz], abs=1e-9), mode


def test_the_lens_blur_of_the_measured_unit_uses_its_focal_length() -> None:
    """The thin-lens blur increases with f^2: 0.3129 px at 0.5 m for the measured unit
    (f = 1372 px x 3 um = 4.116 mm) against 0.3057 px for the nominal 4 mm."""
    focus = unit.optics.best_focus_m(0.5, 0.7)
    assert unit.unit_psf_px(unit.get_unit("measured"), 0.5, focus) == pytest.approx(
        0.3129, abs=5e-5
    )
    assert unit.unit_psf_px(unit.get_unit("design"), 0.5, focus) == pytest.approx(0.3057, abs=5e-5)


def _direct_outline(rig, cam: str, centre_unit_m: np.ndarray, n: int = 720) -> np.ndarray:
    """Image points of the outline of a ball, without the conic of ``projection``: the points
    of the sphere at which the line of sight is a tangent, through ``rig.project`` (the
    projection with the lens distortion)."""
    eye = np.zeros(3) if cam == "a" else np.asarray(rig.t_unit_cam_b, dtype=np.float64)
    v = centre_unit_m - eye
    dist = float(np.linalg.norm(v))
    axis = v / dist
    e1 = np.cross(axis, [0.0, 1.0, 0.0])
    e1 /= np.linalg.norm(e1)
    e2 = np.cross(axis, e1)
    # The circle of the tangent points: nearer to the camera than the centre of the ball.
    c = centre_unit_m - (BALL_RADIUS_M**2 / dist) * axis
    rho = BALL_RADIUS_M * math.sqrt(1.0 - (BALL_RADIUS_M / dist) ** 2)
    a = np.linspace(0.0, 2.0 * math.pi, n, endpoint=False)
    pts = c + rho * (np.cos(a)[:, None] * e1 + np.sin(a)[:, None] * e2)
    return rig.project(cam, pts)


def test_the_fixture_view_of_the_measured_unit_agrees_with_a_direct_outline() -> None:
    """One row of table ``fixture_view`` of the measured unit (0.5 m, the nominal place)
    against the outline of each ball made from tangent lines of sight: the distance from the
    edge of the image and the gap between two ball images. The ellipse of a pinhole gives
    other values with the lens distortion."""
    p = unit.get_unit("measured").placement(0.5)
    edge = math.inf
    gap = math.inf
    for cam in CAMERAS:
        circles = []
        for ball in fx.design_balls().values():
            pts = _direct_outline(p.rig, cam, p.geometry.fixture_to_unit(ball))
            edge = min(
                edge,
                float(pts[:, 0].min()) + 0.5,
                IMAGE_WIDTH_PX - 0.5 - float(pts[:, 0].max()),
                float(pts[:, 1].min()) + 0.5,
                IMAGE_HEIGHT_PX - 0.5 - float(pts[:, 1].max()),
            )
            # The least-squares circle (algebraic) through the outline.
            m = np.column_stack([2.0 * pts, np.ones(len(pts))])
            (cx, cy, k), *_ = np.linalg.lstsq(m, (pts**2).sum(axis=1), rcond=None)
            circles.append((cx, cy, math.sqrt(k + cx * cx + cy * cy)))
        for i in range(len(circles)):
            for j in range(i + 1, len(circles)):
                (x1, y1, r1), (x2, y2, r2) = circles[i], circles[j]
                gap = min(gap, (math.hypot(x1 - x2, y1 - y2) - r1 - r2) / min(r1, r2))
    view = fx.fixture_view(p.rig, p.geometry)
    assert view.all_in_view
    assert view.min_edge_px == pytest.approx(edge, abs=0.05)
    assert view.min_gap_ratio == pytest.approx(gap, abs=0.002)
    # The committed row of the measured unit.
    (row,) = [
        r
        for r in _csv(DESIGN_TABLES / "measured" / "fixture_view.csv")
        if (r["distance_m"], r["height_m"], r["shift_m"]) == ("0.5", "0.1", "0")
    ]
    assert row["all_in_view"] == "yes"
    assert float(row["min_edge_px"]) == pytest.approx(edge, abs=0.05)
    assert float(row["min_gap_ratio"]) == pytest.approx(gap, abs=0.002)


def test_the_view_centre_of_the_measured_unit_is_the_centre_of_the_baseline() -> None:
    """``view_centre_x_m`` of a unit that is not an ``Arrangement``: camera A plus half the
    baseline along the target line (the unit is level, the baseline along the target line)."""
    u = unit.get_unit("measured")
    for p in (u.placement(0.5), u.placement(0.7), u.placement(0.5, height_m=0.15, shift_m=0.05)):
        assert p.view_centre_x_m - p.cam_a_fixture_m[0] == pytest.approx(
            u.baseline_m / 2.0, abs=1e-12
        )
        assert p.view_centre_x_m == pytest.approx(
            0.5 * (p.cam_a_fixture_m[0] + p.cam_b_fixture_m[0]), abs=1e-5
        )
    assert u.baseline_m / 2.0 == pytest.approx(0.12272, abs=1e-5)


def test_the_optical_centre_model() -> None:
    kw = dict(design_baseline_mm=250.0, design_turn_deg=11.7683, design_depth_mm=10.0)
    m = unit.bar_model(10.0, 11.7683, 11.7683, **kw)
    assert m.baseline_mm == pytest.approx(250.0, abs=1e-9)
    # Camera B in camera frame A of the design (calibration-fixture-spec 6.1).
    assert (m.t_x_mm, m.t_z_mm) == pytest.approx((244.7, 51.0), abs=0.05)
    # More depth, shorter baseline: 2 sin(turn) for each millimetre.
    m2 = unit.bar_model(11.0, 11.7683, 11.7683, **kw)
    assert m.baseline_mm - m2.baseline_mm == pytest.approx(
        2 * math.sin(math.radians(11.7683)), abs=1e-9
    )
    d = unit.depth_for_baseline_mm(245.6, 11.7683, 11.7683, **kw)
    assert d - 10.0 == pytest.approx(10.8, abs=0.05)  # the calculation of issue #218
    assert unit.bar_model(d, 11.7683, 11.7683, **kw).baseline_mm == pytest.approx(245.6, abs=1e-6)


def test_the_optical_centre_model_with_the_measured_turns() -> None:
    """Row "depth for the measured baseline, measured turns" of table ``optical_centre``
    (camera-geometry-study.md section 13.1): the depth is along the optical axis of each
    camera, which has the measured turn (11.66 and 10.73 degrees), not the design turn."""
    u = unit.get_unit("measured")
    kw = dict(design_baseline_mm=250.0, design_turn_deg=11.7683, design_depth_mm=10.0)
    turn_a, turn_b = unit.camera_turns_deg(u.rig)
    d = unit.depth_for_baseline_mm(1e3 * u.baseline_m, turn_a, turn_b, **kw)
    assert d == pytest.approx(22.26, abs=0.005)
    m = unit.bar_model(d, turn_a, turn_b, **kw)
    assert m.baseline_mm == pytest.approx(245.434, abs=0.001)
    assert m.t_z_mm == pytest.approx(49.69, abs=0.005)
    assert m.t_x_mm == pytest.approx(240.35, abs=0.005)
    # The measured position of camera B along the optical axis of camera A is 49.62 mm.
    assert m.t_z_mm == pytest.approx(1e3 * float(u.rig.t_unit_cam_b[2]), abs=0.1)
    # The measured turns with the design depth do not give the short baseline.
    assert unit.bar_model(10.0, turn_a, turn_b, **kw).baseline_mm == pytest.approx(
        250.195, abs=0.001
    )


# ----------------------------------------------------------------- the runs


def test_unit_design_gives_the_numbers_of_the_design_path(tmp_path: Path) -> None:
    """The steps of ``unit`` with the design unit against the functions of the design path
    (``run``), with the configuration of the quick subset."""
    out = tmp_path / "design"
    stages = ["views", "fixture", "accuracy_2-6-1750", "accuracy_2-5-2000"]
    stages += ["rendered_2-6-1750_centre"]
    args = ["--unit", "design", "--quick", "--out", str(out)]
    for s in stages:
        args += ["--stage", s]
    assert main(args) == 0
    arr = run.OWNER_ARRANGEMENT
    cfg = unit.QUICK

    # Monte Carlo: the rows of table pattern_accuracy of the design path.
    rows = {
        (r["plan"], r["distance_m"], r["shot_class"], r["covered"]): r
        for r in _csv(out / "accuracy.csv")
    }
    assert len(rows) == 2 * len(cfg.distances) * 4
    for plan in unit.PLANS:
        for d in cfg.distances:
            for cls in SHOT_CLASSES:
                for cov in (False, True):
                    r = simulate(
                        place(arr, d),
                        plan,
                        cls,
                        run.DESIGN_SIGMA_C,
                        covered=cov,
                        trials=cfg.final_trials,
                        aim_sigma_deg=run.AIM_SIGMA_DEG,
                        level_sigma_deg=run.LEVEL_SIGMA_DEG,
                    )
                    row = rows[(plan.label, _text(d), cls.name, "yes" if cov else "no")]
                    assert row["speed_p95_pct"] == _text(r.speed_p95_pct)
                    assert row["vla_p95_deg"] == _text(r.vla_cal_p95_deg)
                    assert row["hla_p95_deg"] == _text(r.hla_cal_p95_deg)
                    assert row["mean_used"] == _text(r.mean_used)

    # Views, FX-1 and the fixture view.
    for row in _csv(out / "views.csv"):
        p = place(arr, float(row["distance_m"]))
        lo, hi = common_view_x(p.rig, p.geometry)
        for key in ("rule_x_min_m", "common_x_min_m"):
            assert row[key] == _text(lo)
        for key in ("rule_x_max_m", "common_x_max_m"):
            assert row[key] == _text(hi)
        assert row["cam_a_x_m"] == _text(float(p.cam_a_fixture_m[0]))
    (row,) = _csv(out / "fixture_fx1.csv")
    p = place(arr, 0.7)
    assert row["fx1_px"] == _text(fx.fixture_accuracy(p.rig, p.geometry).fx1_px())
    ref = {
        (_text(d), _text(h), _text(s)): v
        for d, h, s, v in fx.arrangement_view_check(
            arr,
            distances_m=cfg.view_distances,
            heights_m=cfg.view_heights,
            shifts_m=cfg.view_shifts,
        )
    }
    got = _csv(out / "fixture_view.csv")
    assert len(got) == len(ref)
    for row in got:
        v = ref[(row["distance_m"], row["height_m"], row["shift_m"])]
        assert row["min_gap_ratio"] == _text(v.min_gap_ratio)
        assert row["min_edge_px"] == _text(v.min_edge_px)
        assert row["all_in_view"] == ("yes" if v.all_in_view else "no")

    # Rendered images: step_pattern_rendered of the design path for the same pattern.
    ctx = run.Context(run.QUICK, lambda s: None)
    run.step_pattern_rendered(ctx, {"selected": {"plan": "2+6@1750"}, "alternative": None})
    by_name = {t.name: t for t in ctx.tables}
    (ref_c,) = by_name["pattern_rendered_centres"].rows
    (got_c,) = _csv(out / "rendered_centres.csv")
    for key in ("images", "spread_px", "bias_x_a_px", "bias_x_b_px", "bias_r_px"):
        assert got_c[key] == _text(ref_c[key]), key
    ref_e = by_name["pattern_rendered_e2e"].rows
    got_e = _csv(out / "rendered_e2e.csv")
    assert len(got_e) == len(ref_e) == 2
    for g, r in zip(got_e, ref_e, strict=True):
        for key in ("shot_class", "shots", "speed_mean_pct", "vla_p95_deg", "hla_mean_deg"):
            assert g[key] == _text(r[key]), key
    text = (out / "results.md").read_text(encoding="utf-8")
    assert "This run is not complete" in text and "rest_2-6-1750" in text


def test_the_design_path_gives_the_committed_design_tables() -> None:
    """The design path (the nominal lens) still gives the numbers of the committed tables:
    the Monte Carlo of the two patterns (10 000 trials), the views, FX-1 and the fixture view.
    The tables that need the renderer are not in this test (they take minutes). The files
    have 6 digits and come from Linux: the comparison permits a difference in the last digit.
    """

    def same(text: str, value: float) -> bool:
        return float(text) == pytest.approx(value, rel=2e-5, abs=2e-6)

    arr = run.OWNER_ARRANGEMENT
    committed = [
        r
        for r in _csv(DESIGN_TABLES / "pattern_accuracy.csv")
        if r["plan"] in {p.label for p in unit.PLANS} and r["distance_m"] in ("0.5", "0.7")
    ]
    assert len(committed) == 16
    plans = {p.label: p for p in unit.PLANS}
    classes = {c.name: c for c in SHOT_CLASSES}
    for row in committed:
        r = simulate(
            place(arr, float(row["distance_m"])),
            plans[row["plan"]],
            classes[row["shot_class"]],
            run.DESIGN_SIGMA_C,
            covered=row["covered"] == "yes",
            trials=int(row["trials"]),
            aim_sigma_deg=run.AIM_SIGMA_DEG,
            level_sigma_deg=run.LEVEL_SIGMA_DEG,
        )
        assert same(row["speed_p95_pct"], r.speed_p95_pct), row
        assert same(row["vla_p95_deg"], r.vla_cal_p95_deg), row
        assert same(row["hla_p95_deg"], r.hla_cal_p95_deg), row
        assert same(row["mean_used"], r.mean_used), row
    views = [r for r in _csv(DESIGN_TABLES / "views.csv") if r["arrangement"] == arr.label]
    assert len(views) == 5
    for row in views:
        p = place(arr, float(row["distance_m"]))
        lo, hi = common_view_x(p.rig, p.geometry)
        assert same(row["common_x_min_m"], lo) and same(row["common_x_max_m"], hi)
        assert same(row["view_centre_x_m"], p.view_centre_x_m)
    fx1 = [r for r in _csv(DESIGN_TABLES / "fixture_fx1.csv") if r["arrangement"] == arr.label]
    assert len(fx1) == 2
    for row in fx1:
        p = place(arr, float(row["distance_m"]))
        assert same(row["fx1_px"], fx.fixture_accuracy(p.rig, p.geometry).fx1_px())
    view = _csv(DESIGN_TABLES / "fixture_view.csv")
    ref = fx.arrangement_view_check(arr)
    assert len(view) == len(ref) == 36
    for row, (d, h, s, v) in zip(view, ref, strict=True):
        assert (row["distance_m"], row["height_m"], row["shift_m"]) == (
            _text(d),
            _text(h),
            _text(s),
        )
        assert same(row["min_gap_ratio"], v.min_gap_ratio)
        assert same(row["min_edge_px"], v.min_edge_px)


def _same_rows(ref: list[dict], got: list[dict], keys: dict[str, str], cols: list[str]) -> int:
    """Each row of ``ref`` has a row of ``got`` with the same key and the same text in each
    column of ``cols``. ``keys``: column of ``ref`` to column of ``got``. The number of values."""
    index = {tuple(g[k] for k in keys.values()): g for g in got}
    for r in ref:
        g = index[tuple(r[k] for k in keys)]
        for c in cols:
            assert r[c] == g[c], (r, c, g[c])
    return len(ref) * len(cols)


def test_the_committed_design_unit_tables_agree_with_the_design_tables() -> None:
    """The committed tables of ``--unit design`` (folder ``design-unit``) have the values of
    the committed design tables, where a design table has the value (the same text; the two
    sets of files come from the same platform). camera-geometry-study.md section 18."""
    d, u = DESIGN_TABLES, DESIGN_TABLES / "design-unit"
    plans = {p.label for p in unit.PLANS}
    same = {k: k for k in ("plan", "distance_m")}
    n = 0
    acc = _csv(u / "accuracy.csv")
    acc25 = [g for g in acc if g["sigma_c_px"] == "0.25"]
    n += _same_rows(
        [r for r in _csv(d / "pattern_accuracy.csv") if r["plan"] in plans],
        acc25,
        same | {"shot_class": "shot_class", "covered": "covered"},
        [
            "trials",
            "valid",
            "mean_used",
            "frac_lost",
            "speed_p95_pct",
            "vla_p95_deg",
            "hla_p95_deg",
        ],
    )
    worst = _csv(d / "pattern_worst.csv")
    n += _same_rows(
        [r for r in worst if r["plan"] in plans],
        [g for g in _csv(u / "accuracy_worst.csv") if g["sigma_c_px"] == "0.25"],
        same,
        [c for c in worst[0] if c not in same],
    )
    rec = [
        dict(r, plan="2+5@2000")
        for r in _csv(d / "recommended.csv")
        if r["sigma_c_px"] in ("0.1", "0.25", "0.5")
    ]
    n += _same_rows(
        rec,
        acc,
        same | {k: k for k in ("sigma_c_px", "shot_class", "covered")},
        ["mean_used", "speed_p95_pct", "vla_p95_deg", "hla_p95_deg", "speed_pass", "hla_pass"]
        + ["vla_pass"],
    )
    centre = {
        "centres": [],
        "e2e": [],
        "fixture_rendered": [],
        "rest_centre": [],
        "rest_position": [],
    }
    for name in ("rendered_centres", "rendered_e2e", "fixture_rendered", "rest_centre"):
        key = name.replace("rendered_", "") if name != "fixture_rendered" else name
        centre[key] = [g for g in _csv(u / f"{name}.csv") if g["strobe"] == "centre"]
    centre["rest_position"] = [g for g in _csv(u / "rest_position.csv") if g["strobe"] == "centre"]
    ref = _csv(d / "pattern_rendered_centres.csv")
    n += _same_rows(ref, centre["centres"], same, [c for c in ref[0] if c not in same])
    ref = _csv(d / "pattern_rendered_e2e.csv")
    keys = same | {"shot_class": "shot_class"}
    n += _same_rows(ref, centre["e2e"], keys, [c for c in ref[0] if c not in keys])
    ref = [r for r in _csv(d / "fixture_fx1.csv") if r["arrangement"] == "b250-toed"]
    n += _same_rows(
        ref,
        _csv(u / "fixture_fx1.csv"),
        {"distance_m": "distance_m"},
        ["aim_deg", "level_deg", "scale_pct", "fx1_px", "limited_by"],
    )
    ref = _csv(d / "fixture_view.csv")
    keys = {k: k for k in ("distance_m", "height_m", "shift_m")}
    n += _same_rows(ref, _csv(u / "fixture_view.csv"), keys, [c for c in ref[0] if c not in keys])
    # The design table gives FX-1 at 0.7 m in each row: that column is not compared.
    ref = _csv(d / "fixture_rendered.csv")
    keys = {"distance_m": "distance_m", "frames": "frames"}
    cols = [c for c in ref[0] if c not in keys and c != "fx1_px"]
    n += _same_rows(ref, centre["fixture_rendered"], keys, cols)
    ref = [r for r in _csv(d / "views.csv") if r["arrangement"] == "b250-toed"]
    cols = ["view_centre_x_m", "cam_a_x_m", "cam_a_y_m", "common_x_min_m", "common_x_max_m"]
    cols += ["common_width_m", "common_z_min_m", "common_z_max_m"]
    n += _same_rows(ref, _csv(u / "views.csv"), {"distance_m": "distance_m"}, cols)
    for name in ("rest_centre", "rest_position"):
        ref = [r for r in _csv(d / f"{name}.csv") if r["plan"] == "2+6@1750"]
        keys = {
            k: k for k in ref[0] if k in ("plan", "distance_m", "camera", "tee_sector_excluded")
        }
        n += _same_rows(ref, centre[name], keys, [c for c in ref[0] if c not in keys])
    ref = [
        r
        for r in _csv(d / "dmax.csv")
        if (r["arrangement"], r["plan"]) == ("b250-toed", "2+5@2000")
        and r["sigma_c_px"] in ("0.1", "0.25", "0.5")
    ]
    n += _same_rows(
        ref,
        _csv(u / "dmax.csv"),
        {"plan": "plan", "sigma_c_px": "sigma_c_px"},
        ["speed_dmax_m", "vla_dmax_m", "hla_dmax_m"],
    )
    best = {(g["plan"], g["distances"]): g["sigma_c_max_px"] for g in _csv(u / "sigma_c_max.csv")}
    for name, rule in (("pattern_candidates", "all"), ("required_sigma_c", "0.5 and 0.7")):
        for r in _csv(d / f"{name}.csv"):
            if r["plan"] in plans:
                assert r["sigma_c_max_px"] == best[(r["plan"], rule)], (name, r["plan"])
                n += 1
    assert n == 1125
    # The measured folder has the same tables, and the table of the optical centre.
    names_u = {p.name for p in u.iterdir()}
    names_m = {p.name for p in (DESIGN_TABLES / "measured").iterdir()}
    assert names_m == names_u | {"optical_centre.csv"}
    assert names_m == {f"{t}.csv" for t in unit.TABLE_ORDER} | {"results.md"}
    for folder in (u, DESIGN_TABLES / "measured"):
        assert "This run is not complete" not in (folder / "results.md").read_text(encoding="utf-8")


def test_unit_measured_quick_writes_tables_and_is_repeatable(tmp_path: Path) -> None:
    out1 = tmp_path / "one"
    cache = tmp_path / "cache"
    assert main(["--unit", "measured", "--quick", "--out", str(out1), "--cache", str(cache)]) == 0
    names = sorted(p.name for p in out1.iterdir())
    for n in unit.TABLE_ORDER:
        assert f"{n}.csv" in names, n
    assert len(names) == len(unit.TABLE_ORDER) + 1 and "results.md" in names
    # All the stages are in the cache, and a run from the cache gives the same files.
    assert len(list(cache.glob("unit-measured-quick-*.pkl"))) == len(unit.stage_names(quick=True))
    out2 = tmp_path / "two"
    assert main(["--unit", "measured", "--quick", "--out", str(out2), "--cache", str(cache)]) == 0
    for n in names:
        assert (out1 / n).read_bytes() == (out2 / n).read_bytes(), n
    # Two processes, no cache, the stages without the renderer: the same tables.
    out3 = tmp_path / "three"
    args = ["--unit", "measured", "--quick", "--out", str(out3), "--jobs", "2"]
    for s in ("views", "fixture", "accuracy_2-6-1750", "accuracy_2-5-2000"):
        args += ["--stage", s]
    assert main(args) == 0
    for n in ("views.csv", "unit.csv", "fixture_fx1.csv", "fixture_view.csv", "accuracy.csv"):
        assert (out1 / n).read_bytes() == (out3 / n).read_bytes(), n
    assert not (out3 / "rendered_centres.csv").exists()

    text = (out1 / "results.md").read_text(encoding="utf-8")
    assert "first values of a rough tool" in text and "one set of 20 pairs" in text
    assert "A quick subset" in text and "This run is not complete" not in text
    assert "A CALCULATION, NOT A MEASUREMENT" in text

    # The unit and the two patterns.
    items = {r["item"]: r for r in _csv(out1 / "unit.csv")}
    assert items["baseline mm"]["camera_a"] == "245.43"
    assert items["distortion at the corners px"]["camera_a"] == "73 to 138"
    for n in ("accuracy_worst.csv", "sigma_c_max.csv", "dmax.csv", "rendered_centres.csv"):
        assert {r["plan"] for r in _csv(out1 / n)} == {"2+6@1750", "2+5@2000"}, n
    # The view of the measured lens: the rule of the placement puts the tee 0.08 m from the
    # left edge; the true outline gives a view that is not smaller.
    for r in _csv(out1 / "views.csv"):
        assert float(r["rule_x_min_m"]) == pytest.approx(-0.080, abs=0.0006)
        assert float(r["common_x_min_m"]) <= float(r["rule_x_min_m"])
        assert float(r["common_x_max_m"]) >= float(r["rule_x_max_m"])
    # The optical centre: more depth for the measured baseline.
    oc = {r["model"]: r for r in _csv(out1 / "optical_centre.csv")}
    assert float(oc["design"]["baseline_mm"]) == pytest.approx(250.0, abs=1e-6)
    for key in (
        "depth for the measured baseline, design turns",
        "depth for the measured baseline, measured turns",
    ):
        assert float(oc[key]["baseline_mm"]) == pytest.approx(245.43, abs=0.01)
        assert 10.0 < float(oc[key]["more_depth_mm"]) < 13.0
    # The rendered images of the measured lens: a centre error of the size of the design
    # (a wrong truth of the distorted image would give many pixels).
    for r in _csv(out1 / "rendered_images.csv"):
        assert abs(float(r["dx_px"])) < 2.0 and abs(float(r["dy_px"])) < 2.0
    for r in _csv(out1 / "rendered_e2e.csv"):
        assert float(r["speed_p95_pct"]) < 1.0 and float(r["hla_p95_deg"]) < 0.5
    (fr,) = _csv(out1 / "fixture_rendered.csv")
    assert int(fr["n"]) == 8 and float(fr["rms_total_px"]) < 1.5


def test_the_options_of_the_unit_are_checked(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--unit", "measured", "--list-stages"]) == 0
    listed = capsys.readouterr().out.split()
    assert listed == unit.stage_names()
    assert "rendered_2-6-1750_enclosure" in listed and "spread" in listed
    for bad in (
        ["--jobs", "2"],
        ["--stage", "views"],
        ["--unit", "measured", "--detector"],
        ["--unit", "measured", "--jobs", "0"],
        # --strobe is an option of --detector: --unit does not ignore it without a message.
        ["--unit", "measured", "--strobe", "centre"],
        ["--unit", "design", "--quick", "--strobe", "enclosure", "--list-stages"],
        ["--unit", "measured", "--quick", "--stage", "no-such-stage"],
    ):
        with pytest.raises(SystemExit):
            main(bad)
    capsys.readouterr()
    with pytest.raises(SystemExit):
        main(["--unit", "measured", "--strobe", "centre"])
    assert "--strobe needs --detector" in capsys.readouterr().err
