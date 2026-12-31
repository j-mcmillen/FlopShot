"""The geometry of the two cameras (``flopshot.analysis.geometry``: the image of a ball, the line of
sight, the stereo position) and the lenses, the poses and the designed orientation of the unit
(``flopshot.analysis.lenses``); vision-design.md sections 6.5, 8.5 and 11.4."""

from __future__ import annotations

import math
from dataclasses import replace

import numpy as np
import pytest
from perfect_shot import perfect_shot

from flopshot.analysis.calibration import CameraCalibration, CameraModel
from flopshot.analysis.geometry import (
    ball_circles,
    epipolar_distance_px,
    sphere_circles,
    sphere_from_circles,
    triangulate_circles,
)
from flopshot.analysis.lenses import (
    NOMINAL_R_UNIT_FIXTURE,
    Lenses,
    camera_lenses,
    nominal_r_unit_fixture,
)
from flopshot.analysis.reference import reference
from flopshot.analysis.types import BALL_RADIUS_M


def toed_calibration(toe_deg: float = 0.0) -> CameraCalibration:
    """Two nominal cameras. With ``toe_deg``, each camera is turned by that angle toward the
    other camera (the cameras of the study profile)."""
    if toe_deg == 0.0:
        rot_b = np.eye(3)
    else:
        # Camera A turned to the right by toe; camera B turned to the left: the rotation of B
        # relative to A is 2 x toe about the Y axis.
        a = math.radians(-2.0 * toe_deg)
        rot_b = np.array([[math.cos(a), 0, math.sin(a)], [0, 1, 0], [-math.sin(a), 0, math.cos(a)]])
    return CameraCalibration(
        "unit-test",
        {"a": CameraModel(), "b": CameraModel()},
        rot_b,
        np.array([0.10, 0.0, 0.0]),
    )


def _points(rng: np.random.Generator, n: int, model: CameraModel) -> np.ndarray:
    """Ball centres over the whole image, 0.45 to 0.75 m from the camera."""
    z = rng.uniform(0.45, 0.75, n)
    x = rng.uniform(-0.5, 0.5, n) * z * 1280 / model.fx_px
    y = rng.uniform(-0.5, 0.5, n) * z * 800 / model.fy_px
    return np.column_stack([x, y, z])


@pytest.mark.parametrize("k1", [0.0, -0.12, -0.3])
def test_the_sphere_inversion_is_exact_with_a_strong_lens_distortion(k1):
    # F4 of the review: the inversion was an approximation with distortion (0.36 px at
    # k1 = -0.12, 1.27 px at k1 = -0.3). Now it is the inverse of sphere_circles.
    dist = (k1, 0.05, 0.0005, -0.0003, 0.0) if k1 else (0.0, 0.0, 0.0, 0.0, 0.0)
    model = CameraModel(dist=dist)
    pts = _points(np.random.default_rng(3), 200, model)
    circles = sphere_circles(model, pts, BALL_RADIUS_M)
    d, alpha = sphere_from_circles(model, circles[:, 0], circles[:, 1], circles[:, 2])
    back = d * (BALL_RADIUS_M / np.sin(alpha))[:, None]
    assert np.max(np.linalg.norm(back - pts, axis=1)) < 1e-6  # m
    again = sphere_circles(model, back, BALL_RADIUS_M)
    assert np.max(np.abs(again - circles)) < 1e-3  # px


@pytest.mark.parametrize("k1", [0.0, -0.12, -0.3])
def test_the_circle_of_sphere_circles_is_the_circle_of_the_synthetic_truth(k1):
    # The definition of the circle is the definition of the synthetic truth (the image label).
    from flopshot.synth.camera import CameraModel as SynthModel
    from flopshot.synth.projection import project_sphere

    dist = (k1, 0.05, 0.0005, -0.0003, 0.0) if k1 else (0.0, 0.0, 0.0, 0.0, 0.0)
    model = CameraModel(dist=dist)
    synth = SynthModel(
        fx_px=model.fx_px,
        fy_px=model.fy_px,
        cx_px=model.cx_px,
        cy_px=model.cy_px,
        dist=dist,
        width_px=1280,
        height_px=800,
    )
    pts = _points(np.random.default_rng(4), 50, model)
    truth = [project_sphere(synth, p, BALL_RADIUS_M) for p in pts]
    want = np.array([[t.outline_x_px, t.outline_y_px, t.outline_r_px] for t in truth])
    assert np.max(np.abs(sphere_circles(model, pts, BALL_RADIUS_M) - want)) < 1e-6


def test_the_sphere_correction_is_needed_for_the_epipolar_check():
    # The centre of the ellipse is not the image of the centre of the sphere (section 8.2
    # step 7): far from the image centre the difference is near 1 px or more.
    cal = toed_calibration(8.0)
    p_a = np.array([0.18, -0.12, 0.5])
    rot, t = np.asarray(cal.R_unit_cam_b), np.asarray(cal.t_unit_cam_b)
    p_b = rot.T @ (p_a - t)
    ca = sphere_circles(cal.cameras["a"], p_a[None], BALL_RADIUS_M)
    cb = sphere_circles(cal.cameras["b"], p_b[None], BALL_RADIUS_M)
    da, _ = sphere_from_circles(cal.cameras["a"], ca[:, 0], ca[:, 1], ca[:, 2])
    db, _ = sphere_from_circles(cal.cameras["b"], cb[:, 0], cb[:, 1], cb[:, 2])
    assert epipolar_distance_px(cal, da, db)[0, 0] < 0.01
    # A wrong pair (the next flash, 60 mm further) is far from the epipolar line.
    p_next = p_a + np.array([0.06, -0.012, 0.0])
    cn = sphere_circles(cal.cameras["b"], (rot.T @ (p_next - t))[None], BALL_RADIUS_M)
    dn, _ = sphere_from_circles(cal.cameras["b"], cn[:, 0], cn[:, 1], cn[:, 2])
    assert epipolar_distance_px(cal, da, dn)[0, 0] > 5.0


def test_the_worked_example_of_vision_frames_gives_its_positions():
    """vision-frames.md section 11.1: the nominal lens, camera B parallel at (0.10, 0, 0) m."""
    model = CameraModel()
    points = {
        "p0": np.array([-0.0717, -0.0328, 0.5852]),
        "p1": np.array([-0.0423, -0.0385, 0.5845]),
        "p2": np.array([0.0535, -0.0570, 0.5821]),
    }
    table = {  # camera A (x, y), camera B (x, y), radius: the table of the example
        "p0": (476.1, 324.8, 248.3, 324.8, 48.6),
        "p1": (543.0, 311.7, 314.9, 311.7, 48.7),
        "p2": (762.0, 268.9, 533.0, 268.9, 48.9),
    }
    poses = [(np.eye(3), np.zeros(3)), (np.eye(3), np.array([0.10, 0.0, 0.0]))]
    raw_errors = []
    for name, p in points.items():
        xa, ya, xb, yb, r = table[name]
        # The table gives the images of the centre (pinhole): x = fx X / Z + cx.
        for (x, y), (_, t_cam) in (((xa, ya), poses[0]), ((xb, yb), poses[1])):
            q = p - t_cam
            assert (1333.3 * q[0] / q[2] + 639.5, 1333.3 * q[1] / q[2] + 399.5) == pytest.approx(
                (x, y), abs=0.06
            )
        circ = [ball_circles(model, pose, p)[0] for pose in poses]
        # The circle centres are the images of the centre plus the sphere offset (section
        # 9.6: up to 0.6 px at 390 px from the image centre at 0.6 m).
        assert circ[0][:2] == pytest.approx((xa, ya), abs=0.7)
        assert circ[1][:2] == pytest.approx((xb, yb), abs=0.7)
        # The table gives r = f R / Z; the circle of a ball off the axis is a little larger.
        assert 0.0 <= circ[0][2] - r < 0.4
        sol = triangulate_circles([model, model], poses, circ, [0.25, 0.25], angle_min_rad=0.01)
        np.testing.assert_allclose(sol.p_unit_m[0], p, atol=1e-12)
        # Without the sphere correction (the image of the centre as the circle centre), the
        # position is wrong by the offset: the correction matters.
        raw = [np.array([xa, ya, r]), np.array([xb, yb, r])]
        sol = triangulate_circles([model, model], poses, raw, [0.25, 0.25], angle_min_rad=0.01)
        raw_errors.append(np.max(np.abs(sol.p_unit_m[0] - p)))
    assert max(raw_errors) > 0.0005


def test_parallel_lines_of_sight_give_a_marked_failure():
    model = CameraModel()
    poses = [(np.eye(3), np.zeros(3)), (np.eye(3), np.zeros(3))]  # no baseline
    c = np.array([[700.0, 400.0, 50.0]])
    sol = triangulate_circles([model, model], poses, [c, c], [0.25, 0.25], angle_min_rad=0.01)
    assert sol.reason[0] == "parallel" and np.all(np.isnan(sol.p_unit_m))
    # Almost parallel (a ball very far away): below the angle limit.
    poses[1] = (np.eye(3), np.array([0.001, 0.0, 0.0]))
    sol = triangulate_circles([model, model], poses, [c, c], [0.25, 0.25], angle_min_rad=0.01)
    assert sol.reason[0] == "parallel"


def test_lines_that_meet_behind_a_camera_give_a_marked_failure():
    model = CameraModel()
    poses = [(np.eye(3), np.zeros(3)), (np.eye(3), np.array([0.10, 0.0, 0.0]))]
    # Camera B is to the right: a real ball is more to the left in B. Here it is more to the
    # right: the lines meet behind the cameras.
    ca, cb = np.array([[600.0, 400.0, 50.0]]), np.array([[800.0, 400.0, 50.0]])
    sol = triangulate_circles([model, model], poses, [ca, cb], [0.25, 0.25], angle_min_rad=0.01)
    assert sol.reason[0] == "behind_camera" and np.all(np.isnan(sol.p_unit_cov))
    # A ball behind camera A has no circle.
    assert np.all(np.isnan(ball_circles(model, poses[0], np.array([0.0, 0.0, -0.5]))))
    assert np.all(np.isnan(ball_circles(model, poses[0], np.array([0.0, 0.0, 0.01]))))


def test_the_covariance_of_a_stereo_position_agrees_with_its_error():
    """0.25 px of noise on each circle: the normalised error has the size 1."""
    shot = perfect_shot()
    lenses = camera_lenses(shot.cal, shot.session)
    models, poses = [lenses[c][0] for c in "ab"], [lenses[c][1] for c in "ab"]
    point = shot.positions.moving[1].p_unit_m
    exact = [ball_circles(m, p, point)[0] for m, p in zip(models, poses, strict=True)]
    rng = np.random.default_rng(85)
    noisy = [c + rng.normal(0.0, 0.25, (2000, 3)) for c in exact]
    sol = triangulate_circles(models, poses, noisy, [0.25, 0.25], angle_min_rad=0.01)
    error = sol.p_unit_m - point
    chi2 = np.einsum("ni,nij,nj->n", error, np.linalg.inv(sol.p_unit_cov), error)
    assert chi2.mean() / 3.0 == pytest.approx(1.0, abs=0.1)


# ---------------------------------------------------------------- the lenses


def test_an_image_size_that_is_not_valid_gives_no_lens():
    shot = perfect_shot()
    none = Lenses(shot.cal, shot.session, {"a": (0, 0), "b": (0, 0)})
    assert none.models == {} and none.nominal and not none.stereo
    assert none.missing == {"a": "no_lens", "b": "no_lens"}
    # A size that is not positive for camera B only: camera A keeps its calibrated lens.
    one = Lenses(shot.cal, shot.session, {"a": (1280, 800), "b": (-5, math.nan)})
    assert one.models == {"a": shot.cal.cameras["a"]} and one.missing == {"b": "no_lens"}
    # A key that is not a camera of the unit is ignored.
    both = Lenses(shot.cal, shot.session, {"c": (1280, 800)})  # type: ignore[dict-item]
    assert both.stereo and not both.nominal and both.missing == {}


def test_a_calibration_of_the_image_size_of_one_camera():
    """Section 11.4: camera A keeps its calibrated lens, camera B has the default lens and no
    pose."""
    shot = perfect_shot()
    lenses = Lenses(shot.cal, shot.session, {"a": (1280, 800), "b": (640, 400)})
    assert lenses.nominal and lenses.models["a"] is shot.cal.cameras["a"]
    assert lenses.models["b"].width_px == 640 and lenses.missing == {"b": "no_pose"}
    assert set(camera_lenses(shot.cal, shot.session, {"b": (640, 400)})) == {"a"}


def test_a_pose_of_camera_b_that_is_not_valid_gives_no_pose():
    shot = perfect_shot()
    cal, session = shot.cal, shot.session
    for calibration, sess in (
        (replace(cal, R_unit_cam_b=np.full((3, 3), math.nan)), None),
        (replace(cal, R_unit_cam_b=np.diag([1.0, 1.0, -1.0])), None),  # a mirror
        (replace(cal, t_unit_cam_b=np.zeros(3)), None),  # no baseline
        (replace(cal, t_unit_cam_b=np.full(3, math.nan)), None),
        (cal, replace(session, t_unit_cam_b=np.full(3, math.nan))),
    ):
        lenses = Lenses(calibration, sess, None)
        # The lenses apply; the pose of camera B does not.
        assert not lenses.nominal and not lenses.stereo and lenses.missing == {"b": "no_pose"}


def test_the_session_calibration_gives_the_position_of_camera_b():
    """``t_unit_cam_b`` of the session calibration replaces that of the camera calibration (a scale
    correction of the fixture solver), but not with the status "fail" (section 6.6)."""
    shot = perfect_shot()
    wrong = replace(shot.cal, t_unit_cam_b=shot.cal.t_unit_cam_b * 1.02)
    for session, want in (
        (shot.session, shot.cal.t_unit_cam_b),
        (replace(shot.session, status="fail"), wrong.t_unit_cam_b),
        (None, wrong.t_unit_cam_b),
    ):
        np.testing.assert_allclose(Lenses(wrong, session, None).poses["b"][1], want, atol=1e-12)


# ---------------------------------------------------------------- the nominal orientation


@pytest.mark.parametrize("distance_m", [0.5, 0.7])
def test_the_nominal_orientation_is_that_of_the_designed_mounting(distance_m):
    """The study rig is placed as designed: the VLA is the true one, with the status limit of the
    level. The aim is not known, thus the HLA has no uncertainty (section 8.5)."""
    shot = perfect_shot(distance_m=distance_m, vla_deg=12.0)
    nominal = nominal_r_unit_fixture(shot.cal.R_unit_cam_b, shot.cal.t_unit_cam_b)
    angles = reference(shot.fit, None, nominal=nominal)
    assert angles is not None and angles.orientation_source == "nominal"
    assert angles.vla_deg == pytest.approx(12.0, abs=1e-3)
    assert angles.vla_sigma_deg > 2.0 and angles.hla_sigma_deg is None


def test_the_nominal_orientation_of_parallel_cameras_is_that_of_vision_frames():
    np.testing.assert_allclose(
        nominal_r_unit_fixture(np.eye(3), np.array([0.10, 0.0, 0.0])), NOMINAL_R_UNIT_FIXTURE
    )
    for r, t in ((None, None), (np.full((3, 3), np.nan), np.zeros(3)), (np.eye(3), np.zeros(3))):
        assert nominal_r_unit_fixture(r, t) is NOMINAL_R_UNIT_FIXTURE
    # A baseline that does not go to the right in the image (a left-handed unit): not designed.
    assert nominal_r_unit_fixture(np.eye(3), np.array([-0.1, 0.0, 0.0])) is NOMINAL_R_UNIT_FIXTURE
