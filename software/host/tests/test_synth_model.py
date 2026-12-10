"""Tests of the synthetic camera and scene model without a render (task V2-T1, #69).

The test vectors are the worked examples of vision-frames.md section 11.
"""

from __future__ import annotations

import dataclasses
import math

import cv2
import numpy as np
import pytest

from flopshot.synth import (
    BALL_RADIUS_M,
    FOCAL_NOMINAL_PX,
    CameraModel,
    DragModel,
    FlashPattern,
    SessionGeometry,
    ShotSpec,
    nominal_R_unit_fixture,
    pattern_around_launch,
    place_unit,
    project_ball,
    project_sphere,
    shot_data,
    shot_truth,
    spin_vector_target,
    stereo_rig,
)

# ------------------------------------------------------------ vision-frames.md section 11.1

R_11 = np.array(
    [
        [0.998477, -0.052336, 0.017428],
        [0.008101, -0.173410, -0.984816],
        [0.054564, 0.983458, -0.172722],
    ]
)
T_11 = np.array([-0.0825, -0.0042, 0.5948])
P0_11 = np.array([-0.0717, -0.0328, 0.5852])
P1_11 = np.array([-0.0423, -0.0385, 0.5845])
P2_11 = np.array([0.0535, -0.0570, 0.5821])
FLASH1_US = 48_213_600
FLASH2_US = 48_215_100


def _geometry_11() -> SessionGeometry:
    # The printed matrix has 6 decimals: make it exactly orthonormal (as the fixture solver
    # must, section 6.2) with the nearest rotation.
    u, _, vt = np.linalg.svd(R_11)
    return SessionGeometry(u @ vt, T_11)


def _shot_11(gravity: bool = False) -> tuple[ShotSpec, FlashPattern, SessionGeometry]:
    g = _geometry_11()
    # "A calculated ball gave these positions": speed 65.0 m/s, VLA 12.0, HLA 2.5 degrees.
    # The first position is 30 mm from p0 along the path (|p1_target| = 0.0300 m).
    pattern = FlashPattern(first_us=FLASH1_US, count=2, period_us=1500, width_us=12)
    t1_us = pattern.flashes()[0].t_us
    launch_us = t1_us - 0.030 / 65.0 * 1e6
    shot = ShotSpec(
        ball_speed_mps=65.0,
        vla_deg=12.0,
        hla_deg=2.5,
        launch_us=launch_us,
        ball_fixture_m=tuple(g.unit_to_fixture(P0_11)),
        gravity=gravity,
    )
    return shot, pattern, g


def test_example_11_1_session_geometry() -> None:
    g = _geometry_11()
    assert g.distance_m == pytest.approx(0.6005, abs=5e-5)
    assert g.unit_origin_fixture() == pytest.approx([0.0500, -0.5900, 0.1000], abs=1e-4)
    assert g.unit_to_fixture(P0_11) == pytest.approx([0.0100, -0.0050, 0.0300], abs=1e-4)


def test_example_11_1_positions_from_the_shot() -> None:
    shot, pattern, g = _shot_11()
    truth = shot_truth(shot, g, stereo_rig(0.10), pattern)
    p1, p2 = truth.flashes[0].p_unit_m, truth.flashes[1].p_unit_m
    # The document gives the positions with 0.1 mm resolution.
    assert p1 == pytest.approx(P1_11, abs=0.06e-3)
    assert p2 == pytest.approx(P2_11, abs=0.06e-3)
    # The printed target positions come from two rounded positions: 0.1 mm.
    assert truth.flashes[0].p_target_m == pytest.approx([0.0293, -0.0012, 0.0062], abs=0.1e-3)
    assert truth.flashes[1].p_target_m == pytest.approx([0.1246, -0.0054, 0.0265], abs=0.1e-3)
    # Section 9 steps with the model positions: the exact shot data.
    dt = (truth.flash_us[1] - truth.flash_us[0]) * 1e-6
    v_target = g.dir_to_fixture((p2 - p1) / dt)
    d = shot_data(v_target, np.zeros(3))
    assert d.ball_speed_mps == pytest.approx(65.0, abs=1e-9)
    assert d.vla_deg == pytest.approx(12.0, abs=1e-9)
    assert d.hla_deg == pytest.approx(2.5, abs=1e-9)


def test_example_11_1_hand_calculation_of_the_shot_data() -> None:
    # Steps 1 to 4 of section 11.1 with the printed (rounded) values.
    dt = (FLASH2_US - FLASH1_US) * 1e-6
    v_unit = (P2_11 - P1_11) / dt
    assert v_unit == pytest.approx([63.8667, -12.3333, -1.6000], abs=1e-4)
    v_target = R_11.T @ v_unit
    assert v_target == pytest.approx([63.5822, -2.7773, 13.5355], abs=1e-4)
    d = shot_data(v_target, np.zeros(3))
    assert round(d.ball_speed_mps, 2) == 65.07
    assert round(d.vla_deg, 2) == 12.01
    assert round(d.hla_deg, 2) == 2.50


def test_example_11_1_image_coordinates() -> None:
    """The optional image check of section 11.1: nominal lens, camera B at (0.10, 0, 0)."""
    rig = stereo_rig(0.10)
    table = [
        (P0_11, (476.1, 324.8), (248.3, 324.8), 48.6),
        (P1_11, (543.0, 311.7), (314.9, 311.7), 48.7),
        (P2_11, (762.0, 268.9), (533.0, 268.9), 48.9),
    ]
    for p, a, b, r in table:
        pa, pb = project_ball(rig, "a", p), project_ball(rig, "b", p)
        assert (pa.x_px, pa.y_px) == pytest.approx(a, abs=0.06)
        assert (pb.x_px, pb.y_px) == pytest.approx(b, abs=0.06)
        assert FOCAL_NOMINAL_PX * BALL_RADIUS_M / pa.depth_m == pytest.approx(r, abs=0.06)
        # The silhouette is a little larger than f R / Z off the axis.
        assert pa.nominal_r_px == pytest.approx(r, abs=0.3)
        # x_b = x_a - f b / Z for parallel cameras.
        assert pb.x_px == pytest.approx(pa.x_px - FOCAL_NOMINAL_PX * 0.10 / p[2], abs=1e-9)


def test_ball_centre_against_hand_calculation() -> None:
    """The completion test of #69: a ball centre from the model against a hand calculation.

    Hand calculation for a sphere (X, Y, Z), radius R, pinhole lens:
    image of the centre: x = fx X / Z + cx;
    centre of the silhouette ellipse: x = fx X Z / (Z^2 - R^2) + cx (same for y).
    """
    rig = stereo_rig(0.10)
    x, y, z = P0_11
    r = BALL_RADIUS_M
    f, cx, cy = FOCAL_NOMINAL_PX, 639.5, 399.5
    pa = project_ball(rig, "a", P0_11)
    assert pa.x_px == pytest.approx(f * x / z + cx, abs=1e-9)
    assert pa.y_px == pytest.approx(f * y / z + cy, abs=1e-9)
    assert pa.ellipse.x_px == pytest.approx(f * x * z / (z * z - r * r) + cx, abs=1e-9)
    assert pa.ellipse.y_px == pytest.approx(f * y * z / (z * z - r * r) + cy, abs=1e-9)
    # Numbers: (476.1, 324.8) for the centre, the ellipse centre is 0.2 px farther out.
    assert (pa.x_px, pa.y_px) == pytest.approx((476.10, 324.80), abs=0.05)
    assert pa.ellipse.x_px - pa.x_px == pytest.approx(-0.217, abs=0.002)


def test_silhouette_matches_the_tangent_rays() -> None:
    """Each point of the outline is the image of a ray that touches the sphere."""
    model = CameraModel()
    c = np.array([0.20, -0.12, 0.55])
    proj = project_sphere(model, c)
    e = proj.ellipse
    s = np.linspace(0, 2 * math.pi, 50, endpoint=False)
    ca, sa = math.cos(math.radians(e.angle_deg)), math.sin(math.radians(e.angle_deg))
    px = e.x_px + ca * e.semi_major_px * np.cos(s) - sa * e.semi_minor_px * np.sin(s)
    py = e.y_px + sa * e.semi_major_px * np.cos(s) + ca * e.semi_minor_px * np.sin(s)
    d = model.rays_cam(px, py)
    # Distance from the sphere centre to each ray = R.
    dist = np.linalg.norm(c - (d @ c)[:, None] * d, axis=1)
    assert dist == pytest.approx(np.full(50, BALL_RADIUS_M), abs=1e-12)
    # Off-axis error of vision-design.md section 9.6: 0.58 px at 320 px from the centre, 0.5 m.
    p = project_sphere(model, np.array([320 * 0.5 / FOCAL_NOMINAL_PX, 0.0, 0.5]))
    assert p.ellipse.x_px - p.x_px == pytest.approx(0.58, abs=0.01)


def test_distortion_agrees_with_opencv() -> None:
    model = CameraModel(
        fx_px=1320.0,
        fy_px=1325.0,
        cx_px=642.3,
        cy_px=397.1,
        dist=(-0.21, 0.08, 0.0012, -0.0007, -0.015),
    )
    rng = np.random.default_rng(3)
    pts = np.column_stack(
        [rng.uniform(-0.25, 0.25, 200), rng.uniform(-0.15, 0.15, 200), rng.uniform(0.5, 0.7, 200)]
    )
    ours = model.project_cam(pts)
    cv, _ = cv2.projectPoints(
        pts, np.zeros(3), np.zeros(3), model.camera_matrix(), np.array(model.dist)
    )
    assert ours == pytest.approx(cv.reshape(-1, 2), abs=1e-9)
    # Inverse: the rays of the projected points point at the points.
    d = model.rays_cam(ours[:, 0], ours[:, 1])
    expected = pts / np.linalg.norm(pts, axis=1, keepdims=True)
    assert np.abs(d - expected).max() < 1e-12


@pytest.mark.parametrize("cam_b_turn_deg", [0.0, -6.0])
def test_stereo_round_trip_recovers_the_shot(cam_b_turn_deg: float) -> None:
    """Project the truth positions, triangulate with plain geometry, fit, compare."""
    a = math.radians(cam_b_turn_deg)
    r_b = np.array([[math.cos(a), 0, math.sin(a)], [0, 1, 0], [-math.sin(a), 0, math.cos(a)]])
    rig = stereo_rig(R_unit_cam_b=r_b, t_unit_cam_b=np.array([0.18, 0.01, -0.005]))
    g = place_unit(0.62, height_m=0.12, along_m=-0.05)
    launch = 1_000_000.0
    shot = ShotSpec(52.0, 17.0, -3.5, launch, gravity=False, ball_fixture_m=(0.02, 0.01, 0.04))
    pattern = pattern_around_launch(launch, before=1, after=4, period_us=1200)
    truth = shot_truth(shot, g, rig, pattern)
    moving = truth.moving()
    assert len(moving) == 4
    pts, times = [], []
    for ft in moving:
        rays, origins = [], []
        for cam in ("a", "b"):
            im = ft.images[cam]
            assert im.visible
            r_uc, t_uc = rig.pose(cam)
            m = rig.model(cam)
            d = np.array([(im.x_px - m.cx_px) / m.fx_px, (im.y_px - m.cy_px) / m.fy_px, 1.0])
            rays.append(r_uc @ (d / np.linalg.norm(d)))
            origins.append(t_uc)
        # Midpoint of the shortest segment between the two rays.
        w0 = origins[0] - origins[1]
        b_ = rays[0] @ rays[1]
        den = 1.0 - b_ * b_
        s = (b_ * (rays[1] @ w0) - (rays[0] @ w0)) / den
        t = ((rays[1] @ w0) - b_ * (rays[0] @ w0)) / den
        pts.append(0.5 * (origins[0] + s * rays[0] + origins[1] + t * rays[1]))
        times.append(ft.flash.t_us * 1e-6)
    pts_a, tt = np.array(pts), np.array(times)
    design = np.column_stack([np.ones_like(tt), tt - tt[0]])
    coef, *_ = np.linalg.lstsq(design, pts_a, rcond=None)
    v_target = g.dir_to_fixture(coef[1])
    d = shot_data(v_target, np.zeros(3))
    assert d.ball_speed_mps == pytest.approx(52.0, abs=1e-6)
    assert d.vla_deg == pytest.approx(17.0, abs=1e-6)
    assert d.hla_deg == pytest.approx(-3.5, abs=1e-6)
    # The ball at rest in the fixture frame (section 7).
    assert g.unit_to_fixture(pts_a[0] - coef[1] * (tt[0] - launch * 1e-6)) == pytest.approx(
        [0.02, 0.01, 0.04], abs=1e-9
    )


def test_gravity_changes_the_vla_by_the_documented_amount() -> None:
    # vision-frames.md section 9: g dt / 2 = 0.007 m/s, about 0.006 degrees for two positions,
    # when the first position is at the launch.
    shot, pattern, g = _shot_11(gravity=True)
    shot = dataclasses.replace(shot, launch_us=pattern.flashes()[0].t_us)
    truth = shot_truth(shot, g, stereo_rig(), pattern)
    p1, p2 = truth.flashes[0].p_unit_m, truth.flashes[1].p_unit_m
    d = shot_data(g.dir_to_fixture((p2 - p1) / 0.0015), np.zeros(3))
    assert 12.0 - d.vla_deg == pytest.approx(0.006, abs=0.002)
    assert d.hla_deg == pytest.approx(2.5, abs=1e-9)


def test_target_frame_truth_follows_the_formulas() -> None:
    g = place_unit(0.55)
    launch = 5_000_000.0
    shot = ShotSpec(40.0, 25.0, 4.0, launch, ball_fixture_m=(0.0, -0.03, 0.025))
    pattern = pattern_around_launch(launch, before=2, after=3, period_us=1500)
    truth = shot_truth(shot, g, stereo_rig(), pattern)
    v_t = shot.v_target_mps()
    gvec = np.array([0.0, 0.0, -9.81])
    for ft in truth.flashes:
        tau = max(0.0, (ft.flash.t_us - launch) * 1e-6)
        expected = v_t * tau + 0.5 * gvec * tau * tau
        assert ft.p_target_m == pytest.approx(expected, abs=1e-12)
        assert ft.at_rest == (tau == 0.0)
        assert ft.p_unit_m == pytest.approx(
            g.fixture_to_unit(np.array(shot.ball_fixture_m)) + g.dir_to_unit(expected), abs=1e-12
        )
    assert [f.at_rest for f in truth.flashes] == [True, True, False, False, False]


def test_sign_of_the_horizontal_launch_angle() -> None:
    """vision-frames.md section 12: a positive HLA (to the right, -Y) brings the ball nearer
    to the unit: a larger image and a larger disparity. The ball goes right and up."""
    rig, g = stereo_rig(0.10), place_unit(0.6)
    launch = 0.0
    pattern = pattern_around_launch(launch, before=0, after=3)
    out = {}
    for hla in (-6.0, 0.0, 6.0):
        truth = shot_truth(ShotSpec(60.0, 12.0, hla, launch), g, rig, pattern)
        last = truth.flashes[-1]
        out[hla] = (
            last.images["a"].outline_r_px,
            last.images["a"].x_px - last.images["b"].x_px,
            last.p_target_m[1],
        )
        xs = [f.images["a"].x_px for f in truth.flashes]
        ys = [f.images["a"].y_px for f in truth.flashes]
        assert xs == sorted(xs) and ys == sorted(ys, reverse=True)
    assert out[6.0][0] > out[0.0][0] > out[-6.0][0]
    assert out[6.0][1] > out[0.0][1] > out[-6.0][1]
    assert out[6.0][2] < 0 < out[-6.0][2]
    # Left-handed player: the ball goes from the right to the left of the image (section 13).
    gl = place_unit(0.6, hand="left")
    truth = shot_truth(ShotSpec(60.0, 12.0, 6.0, launch), gl, rig, pattern)
    xs = [f.images["a"].x_px for f in truth.flashes]
    assert xs == sorted(xs, reverse=True)
    # For the left hand, a positive HLA takes the ball away from the unit: smaller image.
    first, last = truth.flashes[0].images["a"], truth.flashes[-1].images["a"]
    assert last.depth_m > first.depth_m


def test_sign_of_an_off_centre_tee() -> None:
    """A tee to the right of the target line (-Y) is nearer to the unit (larger image). The
    lateral position does not change the launch angles (vision-frames.md section 6.3)."""
    rig, g = stereo_rig(0.10), place_unit(0.6)
    radii = {}
    for y in (-0.05, 0.0, 0.05):
        shot = ShotSpec(60.0, 12.0, 2.5, 0.0, ball_fixture_m=(0.0, y, 0.03))
        truth = shot_truth(shot, g, rig, pattern_around_launch(0.0, before=1, after=2))
        radii[y] = truth.at_rest_images["a"].outline_r_px
        assert truth.p0_fixture_m[1] == y
        assert g.unit_to_fixture(truth.p0_unit_m) == pytest.approx([0.0, y, 0.03], abs=1e-12)
        f1, f2 = truth.moving()[0], truth.moving()[1]
        dt = (f2.flash.t_us - f1.flash.t_us) * 1e-6
        v = g.dir_to_fixture((f2.p_unit_m - f1.p_unit_m) / dt)
        assert shot_data(v, np.zeros(3)).hla_deg == pytest.approx(2.5, abs=0.001)
    assert radii[-0.05] > radii[0.0] > radii[0.05]


def test_spin_examples_11_2_and_11_3() -> None:
    d = shot_data(np.array([40.0, 0.0, 10.0]), np.array([6.2, -309.4, 57.8]))
    assert round(d.spin_axis_deg, 2) == 10.00
    assert round(d.spin_rate_rpm, 1) == 3000.2
    d = shot_data(np.array([40.0, 0.0, 10.0]), np.array([32.6, -309.4, -48.0]))
    assert round(d.spin_axis_deg, 2) == -9.99
    assert round(d.spin_rate_rpm, 1) == 3000.0
    v3 = np.array([39.0, -7.0, 9.0])
    d = shot_data(v3, np.array([-53.1, -309.5, -10.7]))
    assert round(d.spin_axis_deg, 2) == -2.00
    assert round(d.spin_rate_rpm, 1) == 3000.4
    assert round(d.hla_deg, 2) == 10.18 and round(d.vla_deg, 2) == 12.80
    # Inverse: the spin vector of a given rate and axis gives the same values back.
    w = spin_vector_target(v3, 2800.0, 7.5)
    back = shot_data(v3, w)
    assert back.spin_rate_rpm == pytest.approx(2800.0, abs=1e-9)
    assert back.spin_axis_deg == pytest.approx(7.5, abs=1e-9)


def test_drag_model_assumption_a10() -> None:
    """About 0.1 % less speed in 3 ms at 60 m/s (vision-design.md assumption A10)."""
    g = place_unit(0.6)
    no_drag = ShotSpec(60.0, 0.0, 0.0, 0.0, gravity=False)
    drag = ShotSpec(60.0, 0.0, 0.0, 0.0, gravity=False, drag=DragModel())
    _, v = drag.flight(g).state_unit(3000.0)
    loss = 1.0 - float(np.linalg.norm(v[0])) / 60.0
    assert loss == pytest.approx(0.001, rel=0.05)
    p_drag = drag.flight(g).position_unit(3000.0)[0]
    p_free = no_drag.flight(g).position_unit(3000.0)[0]
    # Closed form of pure quadratic drag along a line: s = ln(1 + k v0 t) / k.
    k = DragModel().k_per_m
    s = math.log(1 + k * 60.0 * 0.003) / k
    p0 = no_drag.p0_unit_m(g)
    assert float(np.linalg.norm(p_drag - p0)) == pytest.approx(s, abs=1e-9)
    assert float(np.linalg.norm(p_free - p0)) == pytest.approx(0.18, abs=1e-12)


def test_flash_pattern_rules() -> None:
    p = FlashPattern(first_us=1000, count=3, period_us=1500, width_us=12)
    assert p.flash_us() == [1000, 2500, 4000]
    assert [f.t_us for f in p.flashes()] == [1006.0, 2506.0, 4006.0]
    assert [f.flash for f in p.flashes()] == [0, 1, 2]
    q = FlashPattern(first_us=0, offsets_us=(0, 1200, 3000), width_us=20)
    assert q.count == 3 and q.flash_us() == [0, 1200, 3000]
    assert FlashPattern(first_us=0, count=16, period_us=500).count == 16
    with pytest.raises(ValueError):
        FlashPattern(first_us=0, count=17)
    with pytest.raises(ValueError):
        FlashPattern(first_us=0, count=0)
    with pytest.raises(ValueError):
        FlashPattern(first_us=0, count=2, period_us=411, width_us=12)  # gap 399 us
    with pytest.raises(ValueError):
        FlashPattern(first_us=0, offsets_us=(10, 2000))
    pal = pattern_around_launch(10_000.0, before=2, after=3, period_us=1500, first_after_us=300)
    t = [f.t_us for f in pal.flashes()]
    assert sum(1 for x in t if x < 10_000.0) == 2
    assert t[2] == pytest.approx(10_300.0, abs=0.5)


def test_place_unit_passes_the_checks_of_section_6_5() -> None:
    for d in (0.5, 0.6, 0.7):
        g = place_unit(d)
        assert g.distance_m == pytest.approx(d, abs=1e-12)
        assert g.unit_origin_fixture()[1] < 0
        assert g.R_unit_fixture[0, 0] >= 0.707
        assert g.R_unit_fixture[1, 2] <= -0.5
        assert np.linalg.det(g.R_unit_fixture) == pytest.approx(1.0)
    with pytest.raises(ValueError):
        place_unit(0.45)
    with pytest.raises(ValueError):
        place_unit(0.75)
    assert place_unit(1.0, check_range=False).distance_m == pytest.approx(1.0)
    gl = place_unit(0.6, hand="left")
    assert gl.unit_origin_fixture()[1] > 0
    assert gl.R_unit_fixture[0, 0] <= -0.707
    # The nominal orientation (section 12): a camera that looks horizontal at the reference
    # point from the side gives the nominal matrix.
    gn = place_unit(0.6, height_m=0.0, look_at_fixture_m=(0.0, 0.0, 0.0))
    assert gn.R_unit_fixture == pytest.approx(nominal_R_unit_fixture("right"), abs=1e-12)
    gnl = place_unit(0.6, height_m=0.0, look_at_fixture_m=(0.0, 0.0, 0.0), hand="left")
    assert gnl.R_unit_fixture == pytest.approx(nominal_R_unit_fixture("left"), abs=1e-12)


def test_synth_does_not_import_qt() -> None:
    import subprocess
    import sys

    code = (
        "import sys, flopshot.synth, flopshot.synth.objects; "
        "qt = ('PySide6', 'pyqtgraph', 'shiboken6'); "
        "sys.exit(1 if [m for m in sys.modules if m.split('.')[0] in qt] else 0)"
    )
    assert subprocess.run([sys.executable, "-c", code], check=False).returncode == 0
