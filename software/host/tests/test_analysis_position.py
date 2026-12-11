"""Tests of the position step (vision-design.md section 8.3, task V4-T3, issue #85).

- Exactness: perfect circles of the synthetic truth (``associate_rig``) give the positions of the
  truth, with the parallel cameras of the default profile and the toed cameras of the study
  profile, without and with a strong lens distortion. The worked example of vision-frames.md
  section 11.1 gives its positions.
- Monte Carlo: 0.25 px of noise on ``x``, ``y`` and ``r`` (the design value, assumption A1) at
  0.5 m and 0.7 m, both profiles. The error of each axis in millimetres, and the check of the
  reported covariance against the real error (the normalised error: mean and standard
  deviation for each axis).
- The effect of the position error on the ball speed, the VLA and the HLA: a simple
  generalised least-squares fit with gravity in the test (task V4-T4 writes the real fit) of the
  noisy positions against the same fit of the exact positions, over a typical set of shots.
- Rendered frames: the detector of task V4-T1 and the associate step of task V4-T2 on the cases
  that work today (study 0.7 m, default 0.5 m and 0.7 m, driver-56 and wedge-40).
- Degenerate input: parallel lines of sight, a ball behind a camera, values that are not
  finite, a large reprojection error, no camera calibration: a marked failure, no exception.

The tests use the truth only to judge the result. The run prints the measured numbers
(``pytest -s``).
"""

from __future__ import annotations

import math
import subprocess
import sys
from dataclasses import replace
from datetime import UTC, datetime
from functools import cache

import associate_rig as rig
import numpy as np
import pytest
from test_analysis_associate_synth import _render

from flopshot.analysis.associate import associate
from flopshot.analysis.calibration import CameraCalibration, CameraModel, SessionCalibration
from flopshot.analysis.geometry import (
    ball_circles,
    nominal_camera_model,
    radius_points,
    sphere_circles,
    triangulate_circles,
)
from flopshot.analysis.position import position, radius_sigma_px
from flopshot.analysis.settings import AnalysisSettings
from flopshot.analysis.types import (
    BALL_RADIUS_M,
    GRAVITY_MPS2,
    Association,
    BallImage,
    BallObservation,
    StereoPair,
)
from flopshot.synth.calibration import synthetic_session_calibration
from flopshot.synth.sets import profiles

STRONG_LENS = (-0.25, 0.08, 0.001, -0.0005, 0.01)
NO_LENS = (0.0, 0.0, 0.0, 0.0, 0.0)


# ---------------------------------------------------------------- helpers


def _obs(cam, x, y, r, *, sigma=0.25, r_sigma=0.25, sat=0.0, frame=0) -> BallObservation:
    return BallObservation(
        camera=cam,
        frame=frame,
        x=float(x),
        y=float(y),
        r=float(r),
        confidence=0.9,
        centre_sigma_px=sigma,
        r_sigma_px=r_sigma,
        brightness=60.0,
        saturated_fraction=sat,
        arc_deg=360.0,
        merged=False,
    )


def _inside(cal: CameraCalibration, cam: str, x: float, y: float, r: float) -> bool:
    m = cal.cameras[cam]
    return r <= x <= m.width_px - 1 - r and r <= y <= m.height_px - 1 - r


def _association(
    t,
    cal: CameraCalibration,
    *,
    rng: np.random.Generator | None = None,
    noise: float = 0.0,
    drop: dict[str, set[int]] | None = None,
    rest: bool = True,
) -> Association:
    """The association of a perfect shot: the truth circles (with ``noise`` px of normal noise
    on ``x``, ``y`` and ``r``) of each moving image inside the frame, the pairs of the flashes
    with an image in both cameras, and the ball at rest."""
    drop = drop or {}
    moving: dict[str, list[BallImage]] = {"a": [], "b": []}
    pairs = []

    def noisy(cam, p):
        x, y, r = p.outline_x_px, p.outline_y_px, p.outline_r_px
        if rng is not None and noise > 0.0:
            x, y, r = x + rng.normal(0, noise), y + rng.normal(0, noise), r + rng.normal(0, noise)
        return _obs(cam, x, y, r, sigma=max(noise, 0.25), r_sigma=max(noise, 0.25))

    for f in t.flashes:
        if f.at_rest:
            continue
        ims = {}
        for cam in ("a", "b"):
            p = f.images[cam]
            if f.flash.flash in drop.get(cam, ()):
                continue
            if not _inside(cal, cam, p.outline_x_px, p.outline_y_px, p.outline_r_px):
                continue
            ims[cam] = BallImage(noisy(cam, p), False, f.flash.flash, f.flash.t_us)
            moving[cam].append(ims[cam])
        if len(ims) == 2:
            pairs.append(StereoPair(0, f.flash.flash, f.flash.t_us, ims["a"], ims["b"], 0.0))
    at_rest = {"a": None, "b": None}
    if rest:
        for cam in ("a", "b"):
            if cam in drop.get("rest", ()):
                continue
            at_rest[cam] = BallImage(noisy(cam, t.at_rest_images[cam]), True, None, None)
    return Association(
        flashes=(),
        at_rest=at_rest,
        flashes_at_rest=1,
        moving={c: tuple(v) for c, v in moving.items()},
        pairs=tuple(pairs),
        club={"a": (), "b": ()},
        rejected=(),
        ambiguous=False,
    )


def _truth_p(t, flash: int) -> np.ndarray:
    return next(f.p_unit_m for f in t.flashes if f.flash.flash == flash)


def _shot(profile: str, distance_m: float, dist=NO_LENS, **kw) -> rig.Shot:
    prof = profiles.PROFILES[profile]
    values = {"speed_mps": 60.0, "vla_deg": 12.0, "hla_deg": 2.0, "first_after_us": 700.0}
    values.update(kw)
    return rig.Shot(
        profile,
        distance_m,
        values["speed_mps"],
        values["vla_deg"],
        values["hla_deg"],
        values["first_after_us"],
        prof.before,
        dist=dist,
    )


# ---------------------------------------------------------------- exactness

LENS_CASES = [
    pytest.param(p, d, lens, id=f"{p}-{d}m-{name}")
    for p in ("default", "study")
    for d in (0.5, 0.7)
    for lens, name in ((NO_LENS, "pinhole"), (STRONG_LENS, "distortion"))
]


@pytest.mark.parametrize(("profile", "distance_m", "lens"), LENS_CASES)
def test_the_stereo_positions_of_perfect_circles_are_exact(profile, distance_m, lens):
    t, _, cal, session = rig.truth(_shot(profile, distance_m, lens))
    result = position(_association(t, cal), cal, session)
    assert result.method == "stereo" and result.radius_camera is None
    assert len(result.moving) >= 2 and result.failures == ()
    assert [p.t_us for p in result.moving] == sorted(p.t_us for p in result.moving)
    for p in result.moving:
        assert p.method == "stereo" and set(p.images) == {"a", "b"}
        np.testing.assert_allclose(p.p_unit_m, _truth_p(t, p.flash), atol=1e-9)
        assert p.reprojection_px < 1e-6 and p.reprojection_chi2 < 1e-9
        assert max(abs(v) for v in p.radius_residual_px.values()) < 1e-6
        # The covariance is symmetric and positive definite; the depth is the weak direction.
        np.testing.assert_allclose(p.p_unit_cov, p.p_unit_cov.T, rtol=1e-9, atol=1e-18)
        assert np.all(np.linalg.eigvalsh(p.p_unit_cov) > 0.0)
        assert p.uncertainty_m == pytest.approx(math.sqrt(np.linalg.eigvalsh(p.p_unit_cov)[-1]))
    rest = result.at_rest
    assert rest.status == "measured" and rest.method == "stereo"
    np.testing.assert_allclose(rest.p_unit_m, t.p0_unit_m, atol=1e-9)
    np.testing.assert_allclose(rest.p_fixture_m, t.p0_fixture_m, atol=1e-9)
    assert rest.circles["a"].r == pytest.approx(t.at_rest_images["a"].outline_r_px)
    assert rest.flashes_at_rest == 1
    # The images without a stereo position (a ball image at the edge of one frame) are radius
    # positions in ``unused``; the radius positions of the paired images are not there.
    paired = {p.flash for p in result.moving}
    for p in result.unused:
        assert p.method == "radius" and p.flash not in paired and len(p.images) == 1
        np.testing.assert_allclose(p.p_unit_m, _truth_p(t, p.flash), atol=1e-9)


@pytest.mark.parametrize(("profile", "distance_m", "lens"), LENS_CASES)
def test_the_radius_positions_of_perfect_circles_are_exact(profile, distance_m, lens):
    t, _, cal, session = rig.truth(_shot(profile, distance_m, lens))
    every = {f.flash.flash for f in t.flashes}
    for missing, used in (("b", "a"), ("a", "b")):
        result = position(_association(t, cal, drop={missing: every}), cal, session)
        assert result.method == "radius" and result.radius_camera == used
        assert len(result.moving) >= 2
        for p in result.moving:
            assert p.method == "radius" and set(p.images) == {used}
            assert p.reprojection_px is None and p.radius_chi2 is None
            np.testing.assert_allclose(p.p_unit_m, _truth_p(t, p.flash), atol=1e-9)
        # The depth (along the line of sight) is the weak direction of a radius position.
        p = result.moving[0]
        w, v = np.linalg.eigh(p.p_unit_cov)
        line = p.p_unit_m - (np.zeros(3) if used == "a" else cal.t_unit_cam_b)
        assert abs(v[:, -1] @ line) / np.linalg.norm(line) > 0.99
        assert w[-1] > 100.0 * w[0]


def test_the_worked_example_of_vision_frames_gives_its_positions():
    """vision-frames.md section 11.1: the nominal lens, camera B parallel at (0.10, 0, 0) m."""
    model = CameraModel()
    cal = CameraCalibration("example", {"a": model, "b": model}, np.eye(3), [0.10, 0.0, 0.0])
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
    # The step gives the two positions and the ball at rest of the example.
    images = {}
    for name, p in points.items():
        images[name] = [
            _obs(cam, *ball_circles(model, pose, p)[0])
            for cam, pose in zip("ab", poses, strict=True)
        ]
    flash_t = {"p1": 48_213_606.0, "p2": 48_215_106.0}
    moving = {
        cam: tuple(BallImage(images[n][k], False, i + 1, flash_t[n]) for i, n in enumerate(flash_t))
        for k, cam in enumerate("ab")
    }
    pairs = tuple(
        StereoPair(0, i + 1, flash_t[n], moving["a"][i], moving["b"][i], 0.0)
        for i, n in enumerate(flash_t)
    )
    rest = {cam: BallImage(images["p0"][k], True, None, None) for k, cam in enumerate("ab")}
    assoc = Association((), rest, 1, moving, pairs, {}, (), False)
    result = position(assoc, cal)
    assert [p.flash for p in result.moving] == [1, 2]
    np.testing.assert_allclose(result.moving[0].p_unit_m, points["p1"], atol=1e-9)
    np.testing.assert_allclose(result.moving[1].p_unit_m, points["p2"], atol=1e-9)
    np.testing.assert_allclose(result.at_rest.p_unit_m, points["p0"], atol=1e-9)
    assert result.at_rest.p_fixture_m is None  # no session calibration
    # With the session calibration of the example: the ball at rest in the fixture frame is
    # (0.0100, -0.0050, 0.0300) m.
    session = SessionCalibration(
        "example",
        "example",
        "example",
        datetime(2026, 1, 1, tzinfo=UTC),
        "ok",
        R_unit_fixture=[
            [0.998477, -0.052336, 0.017428],
            [0.008101, -0.173410, -0.984816],
            [0.054564, 0.983458, -0.172722],
        ],
        t_unit_fixture=[-0.0825, -0.0042, 0.5948],
        t_unit_cam_b=[0.10, 0.0, 0.0],
        distance_m=0.6005,
        aim_sigma_deg=0.1,
        level_sigma_deg=0.1,
    )
    rest_fixture = position(assoc, cal, session).at_rest.p_fixture_m
    np.testing.assert_allclose(rest_fixture, [0.0100, -0.0050, 0.0300], atol=1e-4)


def test_the_session_calibration_gives_the_position_of_camera_b():
    """Section 8.3 step 2: ``t_unit_cam_b`` of the session calibration replaces the value of the
    camera calibration (a scale correction of the fixture solver)."""
    t, _, cal, session = rig.truth(_shot("study", 0.6))
    wrong = replace(cal, t_unit_cam_b=cal.t_unit_cam_b * 1.02)
    good = position(_association(t, cal), wrong, session)
    np.testing.assert_allclose(
        good.moving[0].p_unit_m, _truth_p(t, good.moving[0].flash), atol=1e-9
    )
    bad = position(_association(t, cal), wrong, None)
    assert np.linalg.norm(bad.moving[0].p_unit_m - _truth_p(t, bad.moving[0].flash)) > 0.005
    # A session calibration with the status "fail" is not used (section 6.6).
    failed = replace(session, status="fail")
    res = position(_association(t, cal), wrong, failed)
    assert res.at_rest.p_fixture_m is None
    np.testing.assert_allclose(res.moving[0].p_unit_m, bad.moving[0].p_unit_m)


# ---------------------------------------------------------------- Monte Carlo


@cache
def _monte_carlo(profile: str, distance_m: float, shots: int, seed: int):
    """Typical shots with 0.25 px of noise: the position errors, the covariances and the shot
    values of the simple fit (noisy positions against the exact positions)."""
    rng = np.random.default_rng([seed, round(distance_m * 10), len(profile)])
    prof = profiles.PROFILES[profile]
    errors, covs, values = [], [], []
    for _ in range(shots):
        shot = _shot(
            profile,
            distance_m,
            speed_mps=float(rng.uniform(35.0, 70.0)),
            vla_deg=float(rng.uniform(8.0, 30.0)),
            hla_deg=float(rng.uniform(-5.0, 5.0)),
            first_after_us=float(rng.uniform(100.0, prof.period_us - 100.0)),
        )
        t, _, cal, session = rig.truth(shot)
        result = position(_association(t, cal, rng=rng, noise=0.25), cal, session)
        if result.method != "stereo":
            continue
        for p in result.moving:
            errors.append(p.p_unit_m - _truth_p(t, p.flash))
            covs.append(p.p_unit_cov)
        values.append(_fit_values(result.moving, t, session))
    return np.array(errors), np.array(covs), np.array(values)


def _gls(times_s, pos, covs, g):
    """The fit of section 8.4 steps 1 and 2 (a simple version for this test): p(t) = p0 + v t
    + g t^2 / 2, generalised least squares. Returns v and its covariance."""
    a_rows, w_blocks, y = [], [], []
    for t, p, c in zip(times_s, pos, covs, strict=True):
        a_rows.append(np.hstack([np.eye(3), t * np.eye(3)]))
        w_blocks.append(np.linalg.inv(c))
        y.append(p - 0.5 * g * t * t)
    n = np.zeros((6, 6))
    b = np.zeros(6)
    for a, w, yy in zip(a_rows, w_blocks, y, strict=True):
        n += a.T @ w @ a
        b += a.T @ w @ yy
    cov = np.linalg.inv(n)
    return (cov @ b)[3:], cov[3:, 3:]


def _angles(v_target):
    vx, vy, vz = v_target
    speed = float(np.linalg.norm(v_target))
    return (
        speed,
        math.degrees(math.atan2(vz, math.hypot(vx, vy))),
        math.degrees(math.atan2(-vy, vx)),
    )


def _fit_values(moving, t, session: SessionCalibration):
    """(speed error %, VLA error deg, HLA error deg, sigma speed %, sigma VLA, sigma HLA)."""
    r = session.R_unit_fixture
    g = -GRAVITY_MPS2 * r[:, 2]
    t0 = moving[0].t_us
    times = [(p.t_us - t0) * 1e-6 for p in moving]
    covs = [p.p_unit_cov for p in moving]
    v, v_cov = _gls(times, [p.p_unit_m for p in moving], covs, g)
    v_true, _ = _gls(times, [_truth_p(t, p.flash) for p in moving], covs, g)
    got, want = _angles(r.T @ v), _angles(r.T @ v_true)
    # The propagated uncertainty of the three values (numerical Jacobian).
    jac = np.zeros((3, 3))
    for k in range(3):
        dv = np.zeros(3)
        dv[k] = 1e-6
        jac[:, k] = (np.array(_angles(r.T @ (v + dv))) - np.array(_angles(r.T @ (v - dv)))) / 2e-6
    sig = np.sqrt(np.diag(jac @ v_cov @ jac.T))
    return (
        100.0 * (got[0] - want[0]) / want[0],
        got[1] - want[1],
        got[2] - want[2],
        100.0 * sig[0] / want[0],
        sig[1],
        sig[2],
    )


MC_CASES = [(p, d) for p in ("default", "study") for d in (0.5, 0.7)]
MC_SHOTS = {"default": 300, "study": 120}


@pytest.mark.parametrize(
    ("profile", "distance_m"), MC_CASES, ids=[f"{p}-{d}m" for p, d in MC_CASES]
)
def test_the_reported_covariance_agrees_with_the_position_error(profile, distance_m):
    errors, covs, _ = _monte_carlo(profile, distance_m, MC_SHOTS[profile], 85)
    assert len(errors) >= 400
    rms_mm = 1000.0 * np.sqrt(np.mean(errors**2, axis=0))
    pred_mm = 1000.0 * np.sqrt(np.mean(covs[:, [0, 1, 2], [0, 1, 2]], axis=0))
    z = errors / np.sqrt(covs[:, [0, 1, 2], [0, 1, 2]])
    chi2 = np.einsum("ni,nij,nj->n", errors, np.linalg.inv(covs), errors)
    print(
        f"\n{profile} {distance_m} m, {len(errors)} positions: RMS error X/Y/Z "
        f"{rms_mm[0]:.3f}/{rms_mm[1]:.3f}/{rms_mm[2]:.3f} mm, reported "
        f"{pred_mm[0]:.3f}/{pred_mm[1]:.3f}/{pred_mm[2]:.3f} mm; normalised error mean "
        f"{np.round(z.mean(axis=0), 3)}, sd {np.round(z.std(axis=0), 3)}, chi2/3 "
        f"{chi2.mean() / 3:.3f}"
    )
    # The vertical error (Y, across both lines of sight) has the size of the error model of
    # section 9.2, D x sigma_c / f. (X has a part of the depth error: the lines of sight to
    # the images away from the centre are not along Z.)
    lateral = distance_m * 0.25 / 1333.3 * 1000.0
    assert rms_mm[1] == pytest.approx(lateral, rel=0.35)
    # The depth (Z) is the weak axis: more than 2 times the other errors.
    assert rms_mm[2] > 2.0 * max(rms_mm[0], rms_mm[1])
    # The covariance tells the real error: normalised errors with mean 0 and sd 1 (+-10 %).
    assert np.all(np.abs(z.mean(axis=0)) < 0.1)
    assert np.all(np.abs(z.std(axis=0) - 1.0) < 0.1)
    assert chi2.mean() / 3.0 == pytest.approx(1.0, abs=0.1)


def test_the_covariance_agrees_with_the_error_with_a_lens_distortion():
    """The study profile at 0.5 m with a strong distortion (fewer shots: the inversion with
    distortion is slower)."""
    rng = np.random.default_rng(851)
    errors, covs = [], []
    for _ in range(25):
        shot = _shot("study", 0.5, STRONG_LENS, first_after_us=float(rng.uniform(100, 1900)))
        t, _, cal, session = rig.truth(shot)
        for p in position(_association(t, cal, rng=rng, noise=0.25), cal, session).moving:
            errors.append(p.p_unit_m - _truth_p(t, p.flash))
            covs.append(p.p_unit_cov)
    e, c = np.array(errors), np.array(covs)
    chi2 = np.einsum("ni,nij,nj->n", e, np.linalg.inv(c), e)
    print(f"\nstudy 0.5 m with distortion, {len(e)} positions: chi2/3 {chi2.mean() / 3:.3f}")
    assert len(e) >= 60
    assert chi2.mean() / 3.0 == pytest.approx(1.0, abs=0.2)


@pytest.mark.parametrize(
    ("profile", "distance_m"), MC_CASES, ids=[f"{p}-{d}m" for p, d in MC_CASES]
)
def test_the_position_error_gives_these_shot_value_errors(profile, distance_m):
    """What the position error means for the ball speed, the VLA and the HLA (a simple fit,
    0.25 px noise). The milestone limits are 1 % and 0.5 degrees for 95 of 100 shots."""
    _, _, values = _monte_carlo(profile, distance_m, MC_SHOTS[profile], 85)
    err, sig = values[:, :3], values[:, 3:]
    p95 = np.percentile(np.abs(err), 95, axis=0)
    sd = err.std(axis=0)
    print(
        f"\n{profile} {distance_m} m, {len(values)} shots: 95th percentile of |error|: speed "
        f"{p95[0]:.3f} %, VLA {p95[1]:.3f} deg, HLA {p95[2]:.3f} deg; sd {np.round(sd, 3)}; "
        f"mean propagated sigma {np.round(sig.mean(axis=0), 3)}"
    )
    # The propagated uncertainty of the fit tells the real spread (+-20 %).
    np.testing.assert_allclose(sd, np.sqrt(np.mean(sig**2, axis=0)), rtol=0.2)
    # The ball speed and the VLA are inside the milestone limits in all cases.
    assert p95[0] < 1.0 and p95[1] < 0.5
    if profile == "study":
        # Study profile (0.25 m, toed, 5 images after the impact): the HLA is in the limit.
        assert p95[2] < 0.5
    else:
        # Default profile (0.10 m, 2 images after the impact): the HLA from the position error
        # alone is above the limit of 0.5 degrees (section 9.4 predicts it).
        assert p95[2] > 0.5


# ---------------------------------------------------------------- rendered frames

RENDER_CASES = [
    ("study", 0.7, "driver-56", 0.25),
    ("study", 0.7, "wedge-40", 0.25),
    ("default", 0.5, "driver-56", 0.25),
    ("default", 0.5, "wedge-40", 0.25),
    ("default", 0.7, "driver-56", 0.25),
    ("default", 0.7, "wedge-40", 0.25),
    ("study", 0.7, "driver-56", 1.0),
    ("default", 0.5, "wedge-40", 1.0),
]


@pytest.mark.parametrize(
    ("profile", "distance_m", "shot", "scale"),
    RENDER_CASES,
    ids=[f"{p}-{d}m-{s}-x{k}" for p, d, s, k in RENDER_CASES],
)
def test_the_positions_of_rendered_frames_agree_with_the_truth(profile, distance_m, shot, scale):
    dets, flashes, cal, sizes, truth = _render(profile, distance_m, shot, "none", scale)
    session = synthetic_session_calibration(truth.geometry, truth.rig)
    assoc = associate(dets, flashes, cal, image_sizes=sizes, session_calibration=session)
    assert not assoc.ambiguous
    result = position(assoc, cal, session, image_sizes=sizes)
    assert result.method == "stereo" and result.failures == ()
    assert len(result.moving) == len(assoc.pairs) >= 2
    errs, zs = [], []
    for p in result.moving:
        e = p.p_unit_m - _truth_p(truth, p.flash)
        errs.append(e)
        zs.append(e / np.sqrt(np.diag(p.p_unit_cov)))
        assert p.reprojection_px < 0.5
        # The radius agrees with the distance (the stereo position does not use it).
        assert max(abs(v) for v in p.radius_residual_px.values()) < 1.0
    e_rest = result.at_rest.p_unit_m - truth.p0_unit_m
    z = np.array(zs)
    print(
        f"\n{profile} {distance_m} m {shot} scale {scale}: {len(errs)} positions, max |error| "
        f"X/Y/Z {np.round(1000 * np.max(np.abs(errs), axis=0), 3)} mm, normalised error mean "
        f"{np.round(z.mean(axis=0), 2)} RMS {np.round(np.sqrt(np.mean(z**2, axis=0)), 2)} "
        f"max {np.abs(z).max():.2f}; ball at rest "
        f"{result.at_rest.status} error {np.round(1000 * e_rest, 3)} mm; reprojection max "
        f"{max(p.reprojection_px for p in result.moving):.3f} px"
    )
    # The real error is inside the reported uncertainty (the floor of 0.25 px is larger than
    # the error of the detector on these frames): no normalised error above 3.
    assert np.abs(z).max() < 3.0
    assert result.at_rest.status == "measured"
    cov_rest = result.at_rest.p_unit_cov
    assert float(e_rest @ np.linalg.inv(cov_rest) @ e_rest) < 25.0


# ---------------------------------------------------------------- one camera and selection


def test_a_flash_in_one_camera_only_is_unused_by_a_stereo_result():
    t, _, cal, session = rig.truth(_shot("study", 0.7))
    moving = [f.flash.flash for f in t.flashes if not f.at_rest]
    result = position(_association(t, cal, drop={"b": {moving[1]}}), cal, session)
    assert result.method == "stereo"
    assert moving[1] not in {p.flash for p in result.moving}
    lone = [p for p in result.unused if p.flash == moving[1]]
    assert len(lone) == 1 and lone[0].method == "radius" and set(lone[0].images) == {"a"}
    np.testing.assert_allclose(lone[0].p_unit_m, _truth_p(t, moving[1]), atol=1e-9)


def test_one_stereo_pair_gives_the_radius_method_of_the_camera_with_more_images():
    t, _, cal, session = rig.truth(_shot("study", 0.7))
    moving = [f.flash.flash for f in t.flashes if not f.at_rest]
    # Camera B shows only the first image: one pair, thus the radius method of camera A.
    result = position(_association(t, cal, drop={"b": set(moving[1:])}), cal, session)
    assert result.method == "radius" and result.radius_camera == "a"
    assert all(p.method == "radius" and set(p.images) == {"a"} for p in result.moving)
    assert len(result.moving) == len(moving)
    # The single stereo position and the radius position of camera B go to ``unused``.
    assert sorted(p.method for p in result.unused) == ["radius", "stereo"]
    # Equal numbers of images: camera A.
    t2, _, cal2, session2 = rig.truth(_shot("default", 0.5))
    m2 = [f.flash.flash for f in t2.flashes if not f.at_rest]
    tie = position(_association(t2, cal2, drop={"a": {m2[0]}, "b": {m2[1]}}), cal2, session2)
    assert tie.method == "radius" and tie.radius_camera == "a"


def test_the_ball_at_rest_in_one_camera_is_estimated_by_its_radius():
    t, _, cal, session = rig.truth(_shot("default", 0.6))
    result = position(_association(t, cal, drop={"rest": {"a"}}), cal, session)
    rest = result.at_rest
    assert rest.status == "estimated" and rest.method == "radius"
    assert rest.circles["a"] is None and rest.circles["b"] is not None
    np.testing.assert_allclose(rest.p_unit_m, t.p0_unit_m, atol=1e-9)
    none = position(_association(t, cal, rest=False), cal, session).at_rest
    assert none.status == "none" and none.method is None and none.p_unit_m is None
    assert none.uncertainty_m is None and none.circles == {"a": None, "b": None}


def test_a_saturated_ball_at_rest_has_a_larger_radius_uncertainty():
    s = AnalysisSettings()
    plain = _obs("a", 600, 400, 57.0)
    saturated = replace(plain, saturated_fraction=0.4)
    assert radius_sigma_px(plain, s, at_rest=True) == 0.25
    assert radius_sigma_px(saturated, s, at_rest=False) == 0.25
    assert radius_sigma_px(saturated, s, at_rest=True) == pytest.approx(0.02 * 57.0)


def test_the_reported_sigmas_are_the_weights_with_the_floor():
    """Section 8.3 step 4: an image with a larger reported uncertainty has less weight."""
    model = CameraModel()
    pose = (np.eye(3), np.zeros(3))
    c = sphere_circles(model, np.array([[0.05, 0.02, 0.6]]), BALL_RADIUS_M)
    small = radius_points(model, pose, c, np.array([[0.25, 0.25, 0.25]]))
    floor = radius_points(model, pose, c, np.array([[0.05, 0.05, 0.05]]))
    large = radius_points(model, pose, c, np.array([[1.0, 1.0, 1.0]]))
    assert np.allclose(small.p_unit_cov, floor.p_unit_cov * 25.0)
    np.testing.assert_allclose(large.p_unit_cov, small.p_unit_cov * 16.0, rtol=1e-9)
    # The position step applies the floor (0.25 px) to the reported values.
    t, _, cal, session = rig.truth(_shot("study", 0.6))
    a = _association(t, cal)
    tiny = replace(
        a,
        pairs=tuple(
            replace(p, a=replace(p.a, obs=replace(p.a.obs, centre_sigma_px=0.01))) for p in a.pairs
        ),
    )
    np.testing.assert_allclose(
        position(tiny, cal, session).moving[0].p_unit_cov,
        position(a, cal, session).moving[0].p_unit_cov,
    )


# ---------------------------------------------------------------- degenerate input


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


@pytest.mark.parametrize(
    "bad",
    [
        {"x": math.nan},
        {"y": math.inf},
        {"r": 0.0},
        {"r": -40.0},
        {"r": math.nan},
        {"centre_sigma_px": math.nan},
        {"r_sigma_px": math.inf},
    ],
    ids=lambda b: "-".join(f"{k}={v}" for k, v in b.items()),
)
def test_values_that_are_not_finite_give_a_marked_failure(bad):
    t, _, cal, session = rig.truth(_shot("study", 0.6))
    a = _association(t, cal)
    flash = a.pairs[2].flash
    broken = replace(a.pairs[2].a.obs, **bad)
    im = replace(a.pairs[2].a, obs=broken)
    a = replace(
        a,
        pairs=tuple(replace(p, a=im) if p.flash == flash else p for p in a.pairs),
        moving={
            "a": tuple(im if i.flash == flash else i for i in a.moving["a"]),
            "b": a.moving["b"],
        },
        at_rest={
            "a": replace(a.at_rest["a"], obs=replace(a.at_rest["a"].obs, **bad)),
            "b": a.at_rest["b"],
        },
    )
    result = position(a, cal, session)
    assert result.method == "stereo"
    reasons = {(f.flash, f.cameras): f.reason for f in result.failures}
    if "r_sigma_px" in bad:
        # The stereo position does not use the radius uncertainty: only the radius positions
        # of camera A fail (the ball at rest then uses camera B).
        assert (flash, ("a",)) in reasons and (flash, ("a", "b")) not in reasons
        assert flash in {p.flash for p in result.moving}
        assert result.at_rest.status == "measured"
        assert not math.isfinite(result.moving[2].radius_chi2)
    else:
        assert reasons[(flash, ("a", "b"))] == "non_finite"
        assert reasons[(flash, ("a",))] == "non_finite"
        assert reasons[(None, ("a", "b"))] == "non_finite"
        assert flash not in {p.flash for p in result.moving}
        # The ball at rest falls back to the radius of camera B.
        assert result.at_rest.status == "estimated" and result.at_rest.method == "radius"
        np.testing.assert_allclose(result.at_rest.p_unit_m, t.p0_unit_m, atol=1e-9)
        # The image of camera B of that flash gives a radius position in ``unused``.
        assert [p.images.keys() for p in result.unused if p.flash == flash] == [{"b"}]
    for p in result.moving:
        assert np.all(np.isfinite(p.p_unit_m)) and np.all(np.isfinite(p.p_unit_cov))


def test_a_pair_with_a_large_reprojection_error_is_removed():
    t, _, cal, session = rig.truth(_shot("study", 0.6))
    a = _association(t, cal)
    flash = a.pairs[1].flash
    moved = replace(a.pairs[1].b, obs=replace(a.pairs[1].b.obs, y=a.pairs[1].b.obs.y + 8.0))
    a = replace(a, pairs=tuple(replace(p, b=moved) if p.flash == flash else p for p in a.pairs))
    result = position(a, cal, session)
    assert any(f.flash == flash and f.reason == "reprojection" for f in result.failures)
    assert flash not in {p.flash for p in result.moving}
    assert {p.flash for p in result.unused} == {flash}


def test_an_empty_or_fully_bad_association_gives_no_position_and_no_exception():
    t, _, cal, session = rig.truth(_shot("default", 0.5))
    empty = Association((), {"a": None, "b": None}, None, {"a": (), "b": ()}, (), {}, (), False)
    result = position(empty, cal, session)
    assert result.method == "none" and result.moving == () and result.radius_camera is None
    assert result.at_rest.status == "none"
    a = _association(t, cal)
    nan = {c: tuple(replace(i, obs=replace(i.obs, x=math.nan)) for i in a.moving[c]) for c in "ab"}
    bad = replace(
        a,
        moving=nan,
        pairs=tuple(replace(p, a=nan["a"][k], b=nan["b"][k]) for k, p in enumerate(a.pairs)),
    )
    result = position(bad, cal, session)
    assert result.method == "none" and result.moving == () and result.unused == ()
    assert {f.reason for f in result.failures} == {"non_finite"}
    assert result.at_rest.status == "measured"


def test_without_a_camera_calibration_only_camera_a_gives_radius_positions():
    """Section 11.4: the nominal lens without distortion and the radius method. The pose of
    camera B in the unit frame is not known."""
    t, _, cal, session = rig.truth(_shot("default", 0.6))
    a = _association(t, cal)
    for calibration, sizes in ((None, None), (cal, {"a": (640, 400), "b": (640, 400)})):
        result = position(a, calibration, session, image_sizes=sizes)
        assert result.nominal_lens and result.method == "radius"
        assert result.radius_camera == "a"
        assert {f.reason for f in result.failures} == {"no_pose"}
        assert all(f.cameras == ("b",) for f in result.failures)
        assert result.at_rest.method == "radius"
    # The nominal lens of the image size: the synthetic lens is the nominal lens, thus the
    # radius positions of camera A are exact.
    result = position(a, None, session, image_sizes={"a": (1280, 800), "b": (1280, 800)})
    np.testing.assert_allclose(
        result.moving[0].p_unit_m, _truth_p(t, result.moving[0].flash), atol=1e-9
    )
    assert nominal_camera_model(1280, 800).fx_px == cal.cameras["a"].fx_px


def test_the_position_module_does_not_import_qt():
    code = (
        "import sys\n"
        "import flopshot.analysis.position\n"
        "qt = ('PySide6', 'shiboken6', 'pyqtgraph')\n"
        "bad = [m for m in sys.modules if m.split('.')[0] in qt]\n"
        "assert not bad, bad\n"
    )
    subprocess.run([sys.executable, "-c", code], check=True)
