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
- Rendered frames: the detector of task V4-T1 (1.2.0) and the associate step of task V4-T2 on
  both profiles at 0.5 m and 0.7 m (driver-56 and wedge-40, and wedge-28 of the study profile at
  0.5 m).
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
from flopshot.analysis.position import centre_sigma_px, position, radius_sigma_px
from flopshot.analysis.settings import AnalysisSettings
from flopshot.analysis.types import (
    BALL_RADIUS_M,
    FOCAL_NOMINAL_PX,
    GRAVITY_MPS2,
    Association,
    BallImage,
    BallObservation,
    StereoPair,
)
from flopshot.synth import ShotSpec
from flopshot.synth.calibration import (
    synthetic_camera_calibration,
    synthetic_session_calibration,
)
from flopshot.synth.measured import measured_unit
from flopshot.synth.sets import profiles
from flopshot.synth.sets.build import BALL_Z_M
from flopshot.synth.shot import shot_truth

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


#: The fields of the truth circle of a ball image (``BallProjection``).
OUTLINE = ("outline_x_px", "outline_y_px", "outline_r_px")


def _flash(t, flash: int):
    return next(f for f in t.flashes if f.flash.flash == flash)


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
        values.append(
            (*_fit_values(result.moving, t, session), _design_sigma_hla(shot, result, cal))
        )
    return np.array(errors), np.array(covs), np.array(values)


def _design_sigma_hla(shot: rig.Shot, result, cal: CameraCalibration) -> float:
    """The HLA uncertainty of the error model, section 9.4 (degrees): ``sigma_Z = sigma_l /
    (sqrt(2) sin(gamma / 2))`` with ``gamma = 2 atan(b / (2 D))``, ``sigma_vZ = sigma_Z / (dt
    sqrt(S_N))``, ``sigma_hla = sigma_vZ / (v cos(vla))``. ``sigma_c`` = 0.25 px, ``D`` the
    session distance, ``N`` and ``dt`` of the positions of the shot."""
    d, b = shot.distance_m, float(np.linalg.norm(cal.t_unit_cam_b))
    sigma_l = d * 0.25 / cal.cameras["a"].fx_px
    sigma_z = sigma_l / (math.sqrt(2.0) * math.sin(math.atan(b / (2.0 * d))))
    times = [p.t_us for p in result.moving]
    n = len(times)
    dt = (times[-1] - times[0]) / (n - 1) * 1e-6
    s_n = n * (n * n - 1) / 12.0
    sigma_vz = sigma_z / (dt * math.sqrt(s_n))
    return math.degrees(sigma_vz / (shot.speed_mps * math.cos(math.radians(shot.vla_deg))))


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


#: The two study profiles: ``study`` (8 flashes, 1750 us) and ``study-7`` (7 flashes, 2000 us);
#: the choice is open (vision-design.md section 5.1, issue #190).
MC_CASES = [(p, d) for p in ("default", "study", "study-7") for d in (0.5, 0.7)]
MC_SHOTS = {"default": 300, "study": 120, "study-7": 120}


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
    # The whitened errors L^-1 e (L L^T = the reported covariance): with a correct covariance
    # their covariance is the identity. A lost correlation (the normalised errors above do not
    # see it) gives off-diagonal values; a wrong scale of one axis gives a diagonal value
    # other than 1.
    white = np.linalg.solve(np.linalg.cholesky(covs), errors[:, :, None])[:, :, 0]
    white_cov = white.T @ white / len(white)
    tail = float(np.mean(chi2 > 7.815))  # chi-square of 3 degrees of freedom: 5 % above
    print(
        f"\n{profile} {distance_m} m, {len(errors)} positions: RMS error X/Y/Z "
        f"{rms_mm[0]:.3f}/{rms_mm[1]:.3f}/{rms_mm[2]:.3f} mm, reported "
        f"{pred_mm[0]:.3f}/{pred_mm[1]:.3f}/{pred_mm[2]:.3f} mm; normalised error mean "
        f"{np.round(z.mean(axis=0), 3)}, sd {np.round(z.std(axis=0), 3)}, chi2/3 "
        f"{chi2.mean() / 3:.3f}; covariance of the whitened errors "
        f"{np.round(white_cov, 3).tolist()}; chi2 above the 95 % point {100 * tail:.1f} %"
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
    # The full covariance, with its correlations: the whitened errors have the identity as
    # their covariance, and the tail of the chi-square is the tail of 3 degrees of freedom
    # (5 % +-2.5 %). The limits are 3 standard errors of the sample values for 460 positions:
    # +-0.2 on the diagonal (the same as +-0.1 on a standard deviation), +-0.15 off the
    # diagonal. A covariance without its correlations gives 0.25 to 0.74 off the diagonal.
    assert np.all(np.abs(np.diag(white_cov) - 1.0) < 0.2)
    assert np.all(np.abs(white_cov[np.triu_indices(3, 1)]) < 0.15)
    assert tail == pytest.approx(0.05, abs=0.025)


def test_the_covariance_agrees_with_the_error_with_a_lens_distortion():
    """The study profile at 0.5 m with a strong distortion (fewer shots: the inversion with
    distortion is slower)."""
    rng = np.random.default_rng(851)
    errors, covs = [], []
    period = profiles.PROFILES["study"].period_us
    for _ in range(25):
        first_after = float(rng.uniform(100, period - 100))
        shot = _shot("study", 0.5, STRONG_LENS, first_after_us=first_after)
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
    err, sig, design = values[:, :3], values[:, 3:6], values[:, 6]
    p95 = np.percentile(np.abs(err), 95, axis=0)
    sd = err.std(axis=0)
    design_rms = float(np.sqrt(np.mean(design**2)))
    print(
        f"\n{profile} {distance_m} m, {len(values)} shots: 95th percentile of |error|: speed "
        f"{p95[0]:.3f} %, VLA {p95[1]:.3f} deg, HLA {p95[2]:.3f} deg; sd {np.round(sd, 3)}; "
        f"mean propagated sigma {np.round(sig.mean(axis=0), 3)}; HLA sigma of section 9.4 "
        f"(RMS over the shots) {design_rms:.3f} deg, ratio sd / design {sd[2] / design_rms:.3f}"
    )
    # The propagated uncertainty of the fit tells the real spread (+-20 %).
    np.testing.assert_allclose(sd, np.sqrt(np.mean(sig**2, axis=0)), rtol=0.2)
    # The ball speed and the VLA are inside the milestone limits in all cases.
    assert p95[0] < 1.0 and p95[1] < 0.5
    # The spread of the HLA error is the prediction of the error model (section 9.4, first
    # order, with N and the interval of each shot): 0.94 to 0.98 of it for the default
    # profile; for the toed study profiles 0.96 (0.5 m) and 0.84 (0.7 m) with 8 flashes, 0.83
    # and 0.85 with 7 flashes (measured 12 December 2026; 0.77 to 0.81 with 7 flashes before
    # pull request #170, another sample). The model is a little pessimistic (section 9.1). For
    # the default profile (0.10 m, 2 images after the impact) the model predicts more than the
    # limit of 0.5 degrees for 95 of 100 shots; the study profiles (0.25 m, toed, up to 6
    # images after the impact with 8 flashes, up to 5 with 7 flashes) less.
    assert 0.7 * design_rms < sd[2] < 1.05 * design_rms
    if profile in ("study", "study-7"):
        assert p95[2] < 0.5


# ---------------------------------------------------------------- rendered frames

#: The cases and the reasons of the flag ``ambiguous`` that the associate step gives (detector
#: 1.2.0, settings 0.3.2). The study profile at 0.5 m works since detector 1.2.0 (detector 1.1.0
#: found no ball at rest there). Its driver shots have the flag ``rival`` (the ball at rest is
#: saturated: the count of the flashes at rest is a range, test_analysis_associate_synth.py);
#: the flag goes on to the positions, and the positions of the pairs still agree with the truth.
RENDER_CASES = [
    ("study", 0.5, "driver-56", 0.25, ("rival",)),
    ("study", 0.5, "wedge-40", 0.25, ()),
    ("study", 0.5, "wedge-28", 0.25, ()),
    ("study", 0.7, "driver-56", 0.25, ()),
    ("study", 0.7, "wedge-40", 0.25, ()),
    ("study-7", 0.5, "driver-56", 0.25, ("rival",)),
    ("study-7", 0.5, "wedge-40", 0.25, ()),
    ("study-7", 0.5, "wedge-28", 0.25, ()),
    ("study-7", 0.7, "driver-56", 0.25, ()),
    ("study-7", 0.7, "wedge-40", 0.25, ()),
    ("default", 0.5, "driver-56", 0.25, ()),
    ("default", 0.5, "wedge-40", 0.25, ()),
    ("default", 0.7, "driver-56", 0.25, ()),
    ("default", 0.7, "wedge-40", 0.25, ()),
    ("study", 0.5, "wedge-40", 1.0, ()),
    ("study", 0.7, "driver-56", 1.0, ()),
    ("study-7", 0.5, "wedge-40", 1.0, ()),
    ("study-7", 0.7, "driver-56", 1.0, ()),
    ("default", 0.5, "wedge-40", 1.0, ()),
]


@pytest.mark.parametrize(
    ("profile", "distance_m", "shot", "scale", "reasons"),
    RENDER_CASES,
    ids=[f"{p}-{d}m-{s}-x{k}" for p, d, s, k, _ in RENDER_CASES],
)
def test_the_positions_of_rendered_frames_agree_with_the_truth(
    profile, distance_m, shot, scale, reasons
):
    dets, flashes, cal, sizes, truth = _render(profile, distance_m, shot, "none", scale)
    session = synthetic_session_calibration(truth.geometry, truth.rig)
    assoc = associate(dets, flashes, cal, image_sizes=sizes, session_calibration=session)
    assert assoc.reasons == reasons and assoc.ambiguous == bool(reasons)
    result = position(assoc, cal, session, image_sizes=sizes)
    assert result.ambiguous == bool(reasons) and result.ambiguous_reasons == reasons
    assert result.method == "stereo" and result.failures == ()
    assert len(result.moving) == len(assoc.pairs) >= 2
    # A ball image that the edge of the image cuts (its truth circle is not inside the frame)
    # can give a biased circle (vision-design.md section 7.4). Such a position is either
    # marked with ``radius_contradiction`` (the quality step then gives no ``measured`` value
    # from it) or accurate inside the error model of a whole image: the checks below are for
    # all positions except the marked cut ones. The review of pull request #187 (full size,
    # the milestone records): of 27 cut positions 7 were marked (all cut by more than half,
    # errors 3 mm to 12.5 mm), 20 were not marked (cut 4 % to 59 %, errors 0.15 mm or less);
    # about 150 positions moved to cut 10 %, 30 % or 50 % at the four edges: none marked, all
    # accurate. Since pull request #170 the 8 flashes of the study profile put the last image
    # of study 0.5 m wedge-40 at the top edge of camera B (scale 0.25: y 11 px, r 17 px).
    cut = {
        p.flash
        for p in result.moving
        if not all(
            _inside(cal, c, *(getattr(_flash(truth, p.flash).images[c], k) for k in OUTLINE))
            for c in ("a", "b")
        )
    }
    marked_cut = {p.flash for p in result.moving if p.flash in cut and p.radius_contradiction}
    assert len(result.moving) - len(marked_cut) >= 2
    t_b = np.asarray(cal.t_unit_cam_b)
    errs, zs, ratios = [], [], []
    for p in [*(p for p in result.moving if p.flash not in marked_cut), result.at_rest]:
        e = p.p_unit_m - (truth.p0_unit_m if p is result.at_rest else _truth_p(truth, p.flash))
        errs.append(e)
        zs.append(e / np.sqrt(np.diag(p.p_unit_cov)))
        # The error in mm against the error model of the design (sigma_c = 0.25 px at the full
        # image size, f = 1333.3 px): section 9.2 for the error across the line of sight
        # (0.094 mm at 0.5 m, 0.13 mm at 0.7 m), section 9.4 for the depth error along the
        # line of sight from the centre of the baseline, with the real angle gamma between
        # the two lines of sight.
        line = p.p_unit_m - t_b / 2.0
        dist = float(np.linalg.norm(line))
        u = line / dist
        sigma_l = dist * 0.25 / FOCAL_NOMINAL_PX
        gamma = math.acos(
            float(p.p_unit_m @ (p.p_unit_m - t_b))
            / (np.linalg.norm(p.p_unit_m) * np.linalg.norm(p.p_unit_m - t_b))
        )
        sigma_z = sigma_l / (math.sqrt(2.0) * math.sin(gamma / 2.0))
        depth = abs(float(e @ u))
        across = float(np.linalg.norm(e - (e @ u) * u))
        ratios.append((across / sigma_l, depth / sigma_z))
    for p in result.moving:
        if p.flash in marked_cut:
            continue
        assert p.reprojection_px < 0.5
        # The radius agrees with the distance (the stereo position does not use it).
        assert max(abs(v) for v in p.radius_residual_px.values()) < 1.0
        assert not p.radius_contradiction
    z, ratio = np.array(zs), np.array(ratios)
    print(
        f"\n{profile} {distance_m} m {shot} scale {scale}: {len(errs) - 1} positions and the "
        f"ball at rest, max |error| X/Y/Z {np.round(1000 * np.max(np.abs(errs), axis=0), 3)} "
        f"mm, normalised error mean {np.round(z.mean(axis=0), 2)} RMS "
        f"{np.round(np.sqrt(np.mean(z**2, axis=0)), 2)} max {np.abs(z).max():.2f}; error / "
        f"design sigma: across max {ratio[:, 0].max():.2f}, depth max {ratio[:, 1].max():.2f}; "
        f"ball at rest {result.at_rest.status}; reprojection max "
        f"{max(p.reprojection_px for p in result.moving):.3f} px; radius_chi2 max "
        f"{max(p.radius_chi2 for p in result.moving):.2f}; cut by the edge {sorted(cut)}, "
        f"of them marked {sorted(marked_cut)}"
    )
    # The error in mm is inside 3 sigma of the design error model, across and along the line
    # of sight, for each moving position and the ball at rest.
    assert np.all(ratio < 3.0)
    # The real error is inside the reported uncertainty (the floor of 0.25 px is larger than
    # the error of the detector on these frames): no normalised error above 3.
    assert np.abs(z).max() < 3.0
    assert result.at_rest.status == "measured"
    e_rest, cov_rest = errs[-1], result.at_rest.p_unit_cov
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


def test_a_merged_image_keeps_the_larger_uncertainty_of_the_detector():
    """Detector 1.2.0 gives a ball image of a merged region the uncertainty
    ``hypot(sigma, 0.02 r)``, and the associate step passes it on as a moving image. The
    position step uses that value as it is: the floor does not remove it and the flag
    ``merged`` does not add to it a second time."""
    t, _, cal, session = rig.truth(_shot("study", 0.6))
    a = _association(t, cal)
    s = AnalysisSettings()
    sigma = math.hypot(0.25, 0.02 * a.pairs[0].a.obs.r)
    assert sigma > s.centre_sigma_floor_px

    def with_a(obs_change):
        pair = a.pairs[0]
        new = replace(pair, a=replace(pair.a, obs=obs_change(pair.a.obs)))
        return replace(a, pairs=(new, *a.pairs[1:]))

    merged = with_a(lambda o: replace(o, merged=True, centre_sigma_px=sigma, r_sigma_px=sigma))
    plain = with_a(lambda o: replace(o, centre_sigma_px=sigma, r_sigma_px=sigma))
    p_merged = position(merged, cal, session).moving[0]
    np.testing.assert_allclose(
        p_merged.p_unit_cov, position(plain, cal, session).moving[0].p_unit_cov
    )
    assert centre_sigma_px(p_merged.images["a"].obs, s) == sigma
    # The larger uncertainty of camera A gives a larger covariance than the floor.
    assert np.trace(p_merged.p_unit_cov) > np.trace(position(a, cal, session).moving[0].p_unit_cov)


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
    # The removed pair goes to ``unused`` (its radius positions), in addition to what the
    # clean association has there (with the 8 flashes of the study profile, the last image of
    # this shot is in camera A only: a radius position in ``unused``).
    clean = position(_association(t, cal), cal, session)
    assert flash not in {p.flash for p in clean.unused}
    assert {p.flash for p in result.unused} == {flash} | {p.flash for p in clean.unused}
    assert {p.flash for p in result.moving} == {p.flash for p in clean.moving} - {flash}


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
    """Section 11.4: the default lens and the radius method. The pose of camera B in the unit
    frame is not known."""
    t, _, cal, session = rig.truth(_shot("default", 0.6))
    a = _association(t, cal)
    # A calibration of another image size than the frames (1280 x 800) does not apply.
    other = replace(
        cal, cameras={c: replace(m, width_px=640, height_px=400) for c, m in cal.cameras.items()}
    )
    for calibration, sizes in ((None, None), (other, {"a": (1280, 800), "b": (1280, 800)})):
        result = position(a, calibration, session, image_sizes=sizes)
        assert result.nominal_lens and result.method == "radius"
        assert result.radius_camera == "a"
        assert {f.reason for f in result.failures} == {"no_pose"}
        assert all(f.cameras == ("b",) for f in result.failures)
        assert result.at_rest.method == "radius"
    # The lens of these images is the nominal lens, not the default lens of the analysis
    # (the measured lens of one unit, issue #230): without a calibration the positions are
    # wrong by more than 1 mm.
    sizes = {"a": (1280, 800), "b": (1280, 800)}
    result = position(a, None, session, image_sizes=sizes)
    assert nominal_camera_model(1280, 800).fx_px == cal.cameras["a"].fx_px
    assert np.linalg.norm(result.moving[0].p_unit_m - _truth_p(t, result.moving[0].flash)) > 1e-3


@pytest.mark.parametrize("scale", [1.0, 0.5])
def test_without_a_camera_calibration_the_positions_of_the_measured_unit_are_exact(scale):
    """Section 11.4 (issue #230): the default lens is the measured lens of the unit of the
    owner, scaled to the image. For the exact circles of the measured unit, the radius
    positions of camera A without a camera calibration are exact."""
    unit_rig, geometry = measured_unit(0.6, scale=scale)
    cal = synthetic_camera_calibration(unit_rig)
    prof = profiles.PROFILES["study"]
    spec = ShotSpec(
        ball_speed_mps=60.0,
        vla_deg=12.0,
        hla_deg=2.0,
        launch_us=rig.LAUNCH_US,
        spin_rate_rpm=3000.0,
        spin_axis_deg=0.0,
        club_speed_mps=60.0 / 1.45,
        ball_fixture_m=(0.0, 0.0, BALL_Z_M),
    )
    t = shot_truth(spec, geometry, unit_rig, profiles.pattern(prof, rig.LAUNCH_US, 700.0))
    a = _association(t, cal)
    w, h = cal.cameras["a"].width_px, cal.cameras["a"].height_px
    result = position(a, None, None, image_sizes={"a": (w, h), "b": (w, h)})
    assert result.nominal_lens and result.method == "radius" and result.radius_camera == "a"
    assert len(result.moving) >= 3
    for p in result.moving:
        np.testing.assert_allclose(p.p_unit_m, _truth_p(t, p.flash), atol=1e-9)
    # With the nominal lens as a calibration, the same circles give positions that are wrong.
    nominal = nominal_camera_model(w, h)
    wrong = position(a, replace(cal, cameras={"a": nominal, "b": nominal}), None, image_sizes=None)
    assert max(np.linalg.norm(p.p_unit_m - _truth_p(t, p.flash)) for p in wrong.moving) > 1e-3


def _replace_images(a: Association, cam: str, **kw) -> Association:
    """The association with ``kw`` replaced in each observation of camera ``cam`` (the moving
    images, the pairs and the ball at rest)."""

    def fix(im: BallImage) -> BallImage:
        return replace(im, obs=replace(im.obs, **kw))

    moving = dict(a.moving)
    moving[cam] = tuple(fix(i) for i in a.moving[cam])
    pairs = tuple(replace(p, **{cam: fix(getattr(p, cam))}) for p in a.pairs)
    rest = dict(a.at_rest)
    rest[cam] = None if a.at_rest[cam] is None else fix(a.at_rest[cam])
    return replace(a, moving=moving, pairs=pairs, at_rest=rest)


def _reasons(result) -> dict[str, int]:
    out: dict[str, int] = {}
    for f in result.failures:
        out[f.reason] = out.get(f.reason, 0) + 1
    return out


def test_an_image_size_that_is_not_valid_gives_no_lens_and_no_exception():
    """Finding 6 of the review of pull request #175: a size of 0 x 0 raised ValueError, an
    unknown camera key raised KeyError."""
    t, _, cal, session = rig.truth(_shot("study", 0.6))
    a = _association(t, cal)
    for calibration in (None, cal):
        result = position(a, calibration, session, image_sizes={"a": (0, 0), "b": (0, 0)})
        assert result.method == "none" and result.moving == () and result.nominal_lens
        assert set(_reasons(result)) == {"no_lens"}
        assert result.at_rest.status == "none"
    # A size that is not positive for camera B only: camera A keeps its calibrated lens.
    result = position(a, cal, session, image_sizes={"a": (1280, 800), "b": (-5, math.nan)})
    assert result.method == "radius" and result.radius_camera == "a" and result.nominal_lens
    assert set(_reasons(result)) == {"no_lens"}
    np.testing.assert_allclose(
        result.moving[0].p_unit_m, _truth_p(t, result.moving[0].flash), atol=1e-9
    )
    # A key that is not a camera of the unit is ignored.
    result = position(a, cal, session, image_sizes={"c": (1280, 800)})  # type: ignore[dict-item]
    assert result.method == "stereo" and result.failures == ()


def test_the_lens_of_each_camera_is_the_lens_of_the_associate_step():
    """Finding 7: a calibration with the image size of camera A only. The associate step
    (``associate._models``) uses the calibrated lens of camera A; the position step does the
    same (it used the lens without a calibration before). Camera B has no pose (section 11.4)."""
    t, _, cal, session = rig.truth(_shot("study", 0.6, STRONG_LENS))
    a = _association(t, cal)
    result = position(a, cal, session, image_sizes={"a": (1280, 800), "b": (640, 400)})
    assert result.nominal_lens and result.method == "radius" and result.radius_camera == "a"
    assert set(_reasons(result)) == {"no_pose"}
    for p in result.moving:
        # The calibrated lens with its distortion: exact. The default lens is wrong by mm.
        np.testing.assert_allclose(p.p_unit_m, _truth_p(t, p.flash), atol=1e-9)
    default = position(a, None, session)
    assert max(np.linalg.norm(p.p_unit_m - _truth_p(t, p.flash)) for p in default.moving) > 0.001


def test_a_pose_of_camera_b_that_is_not_valid_gives_no_pose():
    t, _, cal, session = rig.truth(_shot("study", 0.6))
    a = _association(t, cal)
    for calibration, sess in (
        (replace(cal, R_unit_cam_b=np.full((3, 3), math.nan)), None),
        (replace(cal, R_unit_cam_b=np.diag([1.0, 1.0, -1.0])), None),  # a mirror
        (replace(cal, t_unit_cam_b=np.zeros(3)), None),  # no baseline
        (replace(cal, t_unit_cam_b=np.full(3, math.nan)), None),
        (cal, replace(session, t_unit_cam_b=np.full(3, math.nan))),
    ):
        result = position(a, calibration, sess)
        assert result.method == "radius" and result.radius_camera == "a"
        assert not result.nominal_lens  # the lenses apply; the pose of camera B does not
        assert set(_reasons(result)) == {"no_pose"}
        assert all(f.cameras == ("b",) for f in result.failures)
        np.testing.assert_allclose(result.at_rest.p_unit_m, t.p0_unit_m, atol=1e-9)


def test_a_session_calibration_with_values_that_are_not_finite_gives_no_fixture_position():
    t, _, cal, session = rig.truth(_shot("study", 0.6))
    a = _association(t, cal)
    for bad in (
        {"R_unit_fixture": np.full((3, 3), math.nan)},
        {"t_unit_fixture": np.full(3, math.inf)},
    ):
        result = position(a, cal, replace(session, **bad))
        assert result.method == "stereo" and result.at_rest.status == "measured"
        assert result.at_rest.p_fixture_m is None


def test_a_circle_that_cannot_be_a_ball_image_gives_outside_image():
    """A centre far outside the image gave a ball at rest 11 km away; a huge radius gave the
    wrong reason ``parallel``."""
    t, _, cal, session = rig.truth(_shot("study", 0.6))
    a = _association(t, cal)
    for kw in ({"x": 1.0e6}, {"x": 1.0e300}, {"y": -500.0}, {"r": 5000.0}, {"r": 900.0}):
        result = position(_replace_images(a, "a", **kw), cal, session)
        assert result.method == "radius" and result.radius_camera == "b"
        reasons = {(f.flash, f.cameras): f.reason for f in result.failures}
        assert {reasons[(p.flash, ("a", "b"))] for p in a.pairs} == {"outside_image"}
        assert {reasons[(p.flash, ("a",))] for p in a.pairs} == {"outside_image"}
        assert reasons[(None, ("a", "b"))] == "outside_image"
        assert result.at_rest.method == "radius"
        np.testing.assert_allclose(result.at_rest.p_unit_m, t.p0_unit_m, atol=1e-9)


def test_an_uncertainty_larger_than_the_radius_gives_large_sigma():
    """A huge uncertainty gave the wrong reason ``parallel`` (an overflow of the normal
    matrix)."""
    t, _, cal, session = rig.truth(_shot("study", 0.6))
    a = _association(t, cal)
    for sigma in (1.0e300, 1.0e154, 1.0e6, 100.0):
        result = position(_replace_images(a, "b", centre_sigma_px=sigma), cal, session)
        assert result.method == "radius" and result.radius_camera == "a"
        assert set(_reasons(result)) == {"large_sigma"}
    # The radius uncertainty: only the radius positions (the stereo position does not use it).
    result = position(_replace_images(a, "b", r_sigma_px=1.0e300), cal, session)
    assert result.method == "stereo"
    assert {f.cameras for f in result.failures} == {("b",)}
    assert set(_reasons(result)) == {"large_sigma"}


def test_a_zero_uncertainty_gets_the_floor_and_a_negative_one_is_a_failure():
    """Finding 2: the code and the text of section 8.3 now agree. 0 is the limit of a small
    reported uncertainty (the floor applies); a negative value breaks the contract of the
    detector (``non_finite``)."""
    t, _, cal, session = rig.truth(_shot("study", 0.6))
    a = _association(t, cal)
    zero = position(_replace_images(a, "a", centre_sigma_px=0.0, r_sigma_px=0.0), cal, session)
    plain = position(a, cal, session)
    assert zero.failures == () and zero.method == "stereo"
    for p, q in zip(zero.moving, plain.moving, strict=True):
        np.testing.assert_allclose(p.p_unit_cov, q.p_unit_cov)
    s = AnalysisSettings()
    assert radius_sigma_px(_obs("a", 600, 400, 50, r_sigma=0.0), s) == 0.25
    assert math.isnan(radius_sigma_px(_obs("a", 600, 400, 50, r_sigma=-0.1), s))
    for kw in ({"centre_sigma_px": -1.0}, {"centre_sigma_px": -math.inf}):
        result = position(_replace_images(a, "a", **kw), cal, session)
        assert result.method == "radius" and result.radius_camera == "b"
        assert set(_reasons(result)) == {"non_finite"}


def test_a_position_outside_the_distance_range_is_a_failure():
    """A ball 3 m from the unit: the circles are inside the image and the stereo angle is more
    than 1 degree, but the position is not a possible ball position (``out_of_range``). A tiny
    radius gives a radius position far away: also ``out_of_range``."""
    t, _, cal, session = rig.truth(_shot("default", 0.6))
    p = _truth_p(t, next(f.flash.flash for f in t.flashes if not f.at_rest))
    far = p / np.linalg.norm(p) * 3.0
    images = {}
    for cam in ("a", "b"):
        pose = (cal.R_unit_cam_b, cal.t_unit_cam_b) if cam == "b" else (np.eye(3), np.zeros(3))
        x, y, r = ball_circles(cal.cameras[cam], pose, far)[0]
        assert _inside(cal, cam, x, y, r)
        images[cam] = BallImage(_obs(cam, x, y, r), False, 1, 1000.0)
    pair = StereoPair(0, 1, 1000.0, images["a"], images["b"], 0.0)
    a = Association(
        (),
        {"a": None, "b": None},
        None,
        {"a": (images["a"],), "b": (images["b"],)},
        (pair,),
        {},
        (),
        False,
    )
    result = position(a, cal, session)
    assert result.method == "none" and result.moving == () and result.unused == ()
    assert set(_reasons(result)) == {"out_of_range"} and len(result.failures) == 3
    # A radius of 2 px (the ball 14 m away by its radius) with a pair that is in range.
    near = _association(t, cal)
    tiny = _replace_images(near, "a", r=2.0)
    result = position(tiny, cal, session)
    assert result.method == "stereo"
    assert {f.reason for f in result.failures if f.cameras == ("a",)} == {"out_of_range"}
    # The stereo position does not use the radius, but the radius contradicts it.
    assert all(p.radius_contradiction for p in result.moving)


def test_duplicate_pairs_and_images_give_one_position_for_each_flash():
    """Section 8.3 step 5: of two pairs of one flash the pair with the smaller reprojection
    chi-square stays; of two images of one flash in one camera the first stays. The other
    gets the failure ``duplicate``."""
    t, _, cal, session = rig.truth(_shot("study", 0.6))
    a = _association(t, cal)
    worse = [
        replace(p, b=replace(p.b, obs=replace(p.b.obs, y=p.b.obs.y + 0.5))) for p in a.pairs[:2]
    ]
    result = position(replace(a, pairs=(*worse, *a.pairs)), cal, session)
    flashes = [p.flash for p in result.moving]
    assert flashes == sorted(set(flashes)) and len(flashes) == len(a.pairs)
    for p in result.moving:  # the exact pairs stay
        np.testing.assert_allclose(p.p_unit_m, _truth_p(t, p.flash), atol=1e-9)
    assert _reasons(result) == {"duplicate": 2}
    dup = [(f.flash, f.cameras) for f in result.failures]
    assert dup == [(p.flash, ("a", "b")) for p in a.pairs[:2]]
    # Images of camera A only, each twice: the first stays (here a shifted copy).
    shifted = tuple(replace(i, obs=replace(i.obs, x=i.obs.x + 1.0)) for i in a.moving["a"])
    only_a = replace(
        a, pairs=(), moving={"a": (*shifted, *a.moving["a"]), "b": ()}, at_rest=a.at_rest
    )
    result = position(only_a, cal, session)
    assert result.method == "radius" and len(result.moving) == len(a.moving["a"])
    assert _reasons(result) == {"duplicate": len(a.moving["a"])}
    for p, im in zip(result.moving, shifted, strict=True):
        assert p.images["a"] is im


def test_images_without_a_flash_do_not_reach_moving():
    t, _, cal, session = rig.truth(_shot("study", 0.6))
    a = _association(t, cal)
    no_flash = replace(a.moving["a"][0], flash=None, t_us=None)
    pair = replace(a.pairs[0], a=no_flash)
    b = replace(a, moving={"a": (no_flash, *a.moving["a"][1:]), "b": ()}, pairs=(pair,))
    result = position(b, cal, session)
    assert all(p.flash is not None and p.t_us is not None for p in result.moving)
    assert _reasons(result) == {"no_flash": 2}
    assert result.method == "radius" and len(result.moving) == len(a.moving["a"]) - 1
    # An image of the ball at rest in ``moving`` is not a moving image either.
    rest_in_moving = replace(a, moving={"a": (a.at_rest["a"],), "b": ()}, pairs=())
    result = position(rest_in_moving, cal, session)
    assert result.moving == () and _reasons(result) == {"no_flash": 1}


def test_a_single_radius_position_is_marked_as_too_few():
    t, _, cal, session = rig.truth(_shot("study", 0.6))
    a = _association(t, cal)
    one = replace(a, moving={"a": a.moving["a"][:1], "b": ()}, pairs=())
    result = position(one, cal, session)
    assert result.method == "radius" and len(result.moving) == 1 and result.too_few_positions
    assert not position(a, cal, session).too_few_positions
    empty = replace(a, moving={"a": (), "b": ()}, pairs=())
    assert position(empty, cal, session).too_few_positions


def test_the_ambiguity_of_the_association_is_carried_to_the_positions():
    t, _, cal, session = rig.truth(_shot("study", 0.6))
    a = _association(t, cal)
    plain = position(a, cal, session)
    assert not plain.ambiguous and plain.ambiguous_reasons == ()
    marked = position(replace(a, ambiguous=True, reasons=("rival", "no-line")), cal, session)
    assert marked.ambiguous and marked.ambiguous_reasons == ("rival", "no-line")


# ---------------------------------------------------------------- the reprojection gate


def test_the_reprojection_gate_keeps_correct_pairs_with_a_large_honest_uncertainty():
    """Finding 5: the gate of 2 px RMS removed 16 % of the correct pairs when one camera has
    an honest uncertainty of 2 px. The chi-square gate (1 degree of freedom, 10.83) removes 1
    in 1000."""
    t, _, cal, session = rig.truth(_shot("default", 0.5))
    f = next(
        f
        for f in t.flashes
        if not f.at_rest
        and all(
            _inside(
                cal, c, f.images[c].outline_x_px, f.images[c].outline_y_px, f.images[c].outline_r_px
            )
            for c in "ab"
        )
    )
    rng = np.random.default_rng(175)
    pairs = []
    for k in range(1000):
        ims = []
        for cam, sigma in (("a", 2.0), ("b", 0.3)):
            c = f.images[cam]
            x, y = c.outline_x_px + rng.normal(0, sigma), c.outline_y_px + rng.normal(0, sigma)
            ims.append(BallImage(_obs(cam, x, y, c.outline_r_px, sigma=sigma), False, k, 1e3 * k))
        pairs.append(StereoPair(0, k, 1e3 * k, ims[0], ims[1], 0.0))
    a = Association(
        (), {"a": None, "b": None}, None, {"a": (), "b": ()}, tuple(pairs), {}, (), False
    )
    result = position(a, cal, session)
    removed = _reasons(result).get("reprojection", 0)
    old_gate = sum(p.reprojection_px > 2.0 for p in result.moving)
    print(
        f"\n1000 correct pairs, sigma 2 px / 0.3 px: removed {removed}; the old gate (2 px "
        f"RMS) would remove {old_gate}"
    )
    assert result.method == "stereo" and removed <= 5
    assert old_gate > 100
    # The reported covariance stays honest after the gate.
    e = np.array([p.p_unit_m - f.p_unit_m for p in result.moving])
    c = np.array([p.p_unit_cov for p in result.moving])
    chi2 = np.einsum("ni,nij,nj->n", e, np.linalg.inv(c), e)
    assert chi2.mean() / 3.0 == pytest.approx(1.0, abs=0.1)


@pytest.mark.parametrize("profile", ["study", "study-7"])
def test_a_wrong_pair_is_removed_or_marked_by_its_radius(profile):
    """Finding 5: a wrong pair (the images of A and B swapped, or the image of the next flash
    in camera B) can have a small reprojection error with the study profile. The chi-square
    gate removes more of them than the 2 px gate; the radius check marks the others
    (``radius_contradiction``). Correct pairs with 0.25 px of noise are kept and not marked,
    except the rate of the two gates (1 in 1000 each). The two flash patterns of the study."""
    rng = np.random.default_rng(5)
    noise = np.random.default_rng(6)
    wrong = removed = marked = correct = false_marks = lost = 0
    escaped = {"next": 0, "swap": 0}
    for _ in range(100):
        shot = rig.Shot(
            profile,
            float(rng.uniform(0.5, 0.7)),
            float(rng.uniform(35, 70)),
            float(rng.uniform(5, 30)),
            float(rng.uniform(-6, 6)),
            float(rng.uniform(100, 1400)),
            2,
        )
        t, _, cal, session = rig.truth(shot)
        moving = [
            f
            for f in t.flashes
            if not f.at_rest
            and all(
                _inside(
                    cal,
                    c,
                    f.images[c].outline_x_px,
                    f.images[c].outline_y_px,
                    f.images[c].outline_r_px,
                )
                for c in "ab"
            )
        ]
        ims = {
            c: [
                BallImage(
                    _obs(
                        c,
                        f.images[c].outline_x_px,
                        f.images[c].outline_y_px,
                        f.images[c].outline_r_px,
                    ),
                    False,
                    f.flash.flash,
                    f.flash.t_us,
                )
                for f in moving
            ]
            for c in "ab"
        }

        def one(pa: BallImage, pb: BallImage, cal=cal, session=session):
            pair = StereoPair(0, pa.flash, pa.t_us, pa, pb, 0.0)
            a = Association(
                (), {"a": None, "b": None}, None, {"a": (pa,), "b": (pb,)}, (pair,), {}, (), False
            )
            r = position(a, cal, session)
            st = [p for p in r.unused if p.method == "stereo"]
            return st[0] if st else None, _reasons(r)

        for k in range(len(moving)):
            noisy = [
                replace(
                    im,
                    obs=replace(
                        im.obs,
                        **{v: getattr(im.obs, v) + noise.normal(0, 0.25) for v in ("x", "y", "r")},
                    ),
                )
                for im in (ims["a"][k], ims["b"][k])
            ]
            pos, _ = one(*noisy)
            if pos is None:
                lost += 1
                continue
            correct += 1
            false_marks += pos.radius_contradiction
        for k in range(len(moving) - 1):
            swap = (
                replace(ims["b"][k], obs=replace(ims["b"][k].obs, camera="a")),
                replace(ims["a"][k], obs=replace(ims["a"][k].obs, camera="b")),
            )
            for kind, (pa, pb) in (("next", (ims["a"][k], ims["b"][k + 1])), ("swap", swap)):
                pos, reasons = one(pa, pb)
                wrong += 1
                if pos is None:
                    removed += reasons.get("reprojection", 0)
                elif pos.radius_contradiction:
                    marked += 1
                else:
                    escaped[kind] += 1
    print(
        f"\n{wrong} wrong pairs: removed by the gate {removed}, kept and marked {marked}, "
        f"escaped {escaped}; {correct + lost} correct pairs, removed {lost}, marked {false_marks}"
    )
    # Each wrong pair of the next flash is removed or marked. A swapped pair of two nearly
    # equal circles can pass both checks (a known gap: see the test below). Measured rates of
    # the escaped swapped pairs (issue #190, 1000 shots of this loop for each profile, seeds 5,
    # 105, 205, 305 and 405): 7 of 7842 wrong pairs (0.09 %) with the profile ``study`` (8
    # flashes, 1750 us) and 13 of 6564 (0.20 %) with ``study-7`` (7 flashes, 2000 us); for
    # one seed of 200 shots 0 to 3 (8 flashes) and 1 to 5 (7 flashes): 0.38 % at most. No pair
    # of the next flash escaped. The limit 1 % is more than two times the largest rate of 200
    # shots. These 100 shots: 1 of 772 (study, 0.63 m, flash 4) and 2 of 646 (study-7); with
    # fewer shots 1 % is less than one pair and the rate does not mean much.
    assert removed + marked + escaped["swap"] == wrong and escaped["next"] == 0
    assert escaped["swap"] <= 0.01 * wrong
    # The chi-square gate removes 1 correct pair in 1000 if the uncertainties are honest
    # (``reprojection_chi2_max`` 10.83), the radius check marks 1 in 1000 (13.82). These 100
    # shots: 1 of 486 removed, 0 marked (study-7: 0 of 423 removed, 1 marked). 1000 shots:
    # 10 of 4921 removed and 7 marked (study), 7 of 4282 removed and 7 marked (study-7).
    assert lost <= 0.005 * (correct + lost)
    assert false_marks <= 1


def test_known_gap_a_swapped_pair_of_nearly_equal_circles_passes_the_gate_and_the_radius():
    """The known gap of the test above: the images of camera A and camera B of one flash
    swapped (the image of B as camera A and the image of A as camera B). At 0.63 m the two
    circles of flash 4 are nearly equal: the swapped pair has a reprojection error of 0.4 px
    and a radius chi-square of 12.2 (the limit is 13.82). The position step keeps it without
    a mark, 2.3 mm from the truth. What is lost: nothing in the position step finds such a
    pair; the associate step must not make it (its pairs come from the epipolar check of the
    two cameras, section 8.2 step 7). The rate in the fuzz of the test above (1000 shots for
    each profile, issue #190): 0.09 % of the wrong pairs with 8 flashes, 0.20 % with 7
    flashes; the escaped pairs are 0.3 mm to 7.9 mm from the truth."""
    shot = rig.Shot("study", 0.6305, 43.21, 15.87, 5.69, 1267.0, 2)
    t, _, cal, session = rig.truth(shot)
    f = _flash(t, 4)
    a_img, b_img = f.images["a"], f.images["b"]
    # The image of camera B as camera A and the image of camera A as camera B.
    pa = BallImage(_obs("a", *(getattr(b_img, k) for k in OUTLINE)), False, 4, f.flash.t_us)
    pb = BallImage(_obs("b", *(getattr(a_img, k) for k in OUTLINE)), False, 4, f.flash.t_us)
    pair = StereoPair(0, 4, f.flash.t_us, pa, pb, 0.0)
    assoc = Association(
        (), {"a": None, "b": None}, None, {"a": (pa,), "b": (pb,)}, (pair,), {}, (), False
    )
    r = position(assoc, cal, session)
    kept = [p for p in r.unused if p.method == "stereo"]
    assert len(kept) == 1 and _reasons(r).get("reprojection", 0) == 0
    p = kept[0]
    print(
        f"\nswapped pair of flash 4: reprojection {p.reprojection_px:.2f} px, radius_chi2 "
        f"{p.radius_chi2:.2f}, error {1000 * np.linalg.norm(p.p_unit_m - f.p_unit_m):.2f} mm"
    )
    assert not p.radius_contradiction
    assert 0.001 < float(np.linalg.norm(p.p_unit_m - f.p_unit_m)) < 0.004


# ---------------------------------------------------------------- calibration sensitivity

CAL_KINDS = ("cx +1 px B", "baseline +0.5 mm", "toe 0.05 deg", "f A +0.1 %")


def _perturbed(cal: CameraCalibration, session: SessionCalibration, kind: str):
    if kind == "cx +1 px B":
        cams = dict(cal.cameras)
        cams["b"] = replace(cams["b"], cx_px=cams["b"].cx_px + 1.0)
        return replace(cal, cameras=cams), session
    if kind == "baseline +0.5 mm":
        t_b = session.t_unit_cam_b
        return cal, replace(session, t_unit_cam_b=t_b * (1.0 + 0.0005 / np.linalg.norm(t_b)))
    if kind == "toe 0.05 deg":
        c, s = math.cos(math.radians(0.05)), math.sin(math.radians(0.05))
        turn = np.array([[c, 0.0, s], [0.0, 1.0, 0.0], [-s, 0.0, c]])
        return replace(cal, R_unit_cam_b=turn @ cal.R_unit_cam_b), session
    cams = dict(cal.cameras)
    cams["a"] = replace(cams["a"], fx_px=cams["a"].fx_px * 1.001, fy_px=cams["a"].fy_px * 1.001)
    return replace(cal, cameras=cams), session


def _biases(profile: str, distance_m: float) -> dict[str, np.ndarray]:
    """The mean error of (speed %, VLA deg, HLA deg) of a simple fit with gravity, perfect
    circles, the analysis with a wrong calibration (4 shots)."""
    rng = np.random.default_rng([86, round(distance_m * 10), len(profile)])
    prof = profiles.PROFILES[profile]
    out: dict[str, list] = {k: [] for k in CAL_KINDS}
    for _ in range(4):
        shot = _shot(
            profile,
            distance_m,
            speed_mps=float(rng.uniform(40.0, 70.0)),
            vla_deg=float(rng.uniform(8.0, 25.0)),
            hla_deg=float(rng.uniform(-4.0, 4.0)),
            first_after_us=float(rng.uniform(100.0, prof.period_us - 100.0)),
        )
        t, _, cal, session = rig.truth(shot)
        a = _association(t, cal)
        g = -GRAVITY_MPS2 * session.R_unit_fixture[:, 2]
        for kind in CAL_KINDS:
            c2, s2 = _perturbed(cal, session, kind)
            res = position(a, c2, s2)
            assert res.method == "stereo"
            times = [(p.t_us - res.moving[0].t_us) * 1e-6 for p in res.moving]
            eye = [np.eye(3)] * len(times)
            v, _ = _gls(times, [p.p_unit_m for p in res.moving], eye, g)
            v_true, _ = _gls(times, [_truth_p(t, p.flash) for p in res.moving], eye, g)
            r = session.R_unit_fixture
            got, want = _angles(r.T @ v), _angles(r.T @ v_true)
            out[kind].append(
                (100.0 * (got[0] - want[0]) / want[0], got[1] - want[1], got[2] - want[2])
            )
    return {k: np.array(v).mean(axis=0) for k, v in out.items()}


#: The HLA bias of a focal length of camera A 0.1 % too long, measured on 10 December 2026
#: (vision-design.md section 8.3, results) plus 15 %: a later change that makes the geometry
#: more sensitive fails this test. The limits of ``study-7`` are the limits of ``study`` (issue
#: #190), because the measured bias is nearly the same for the two patterns. Measured on 12
#: December 2026 (0.5 m / 0.7 m): study 0.118 / 0.159 degrees, study-7 0.117 / 0.159 degrees.
HLA_FOCAL_BIAS_MAX = {
    ("default", 0.5): 0.33,
    ("default", 0.7): 0.46,
    ("study", 0.5): 0.14,
    ("study", 0.7): 0.19,
    ("study-7", 0.5): 0.14,
    ("study-7", 0.7): 0.19,
}


@pytest.mark.parametrize(
    ("profile", "distance_m"), MC_CASES, ids=[f"{p}-{d}m" for p, d in MC_CASES]
)
def test_a_calibration_error_gives_the_shot_value_bias_of_the_design(profile, distance_m):
    """Finding 1: the accuracy of section 8.3 assumes an exact camera calibration. A small
    calibration error gives a bias of the ball speed that is the size of the random error. The
    bias follows the geometry: a disparity error of ``e`` px changes the depth, and thus the
    speed, by ``e D / (f b)`` (section 9.4); a baseline error ``db`` scales all positions by
    ``db / b`` (section 9.6)."""
    t, _, cal, _ = rig.truth(_shot(profile, distance_m))
    b = float(np.linalg.norm(cal.t_unit_cam_b))
    f = cal.cameras["a"].fx_px
    per_px = 100.0 * distance_m / (f * b)  # speed bias (%) of a disparity error of 1 px
    bias = _biases(profile, distance_m)
    print(
        f"\n{profile} {distance_m} m: mean bias (speed %, VLA deg, HLA deg): "
        + "; ".join(f"{k} {np.round(v, 3).tolist()}" for k, v in bias.items())
        + f"; 1 px of disparity predicts {per_px:.3f} %"
    )
    assert bias["baseline +0.5 mm"][0] == pytest.approx(100.0 * 0.0005 / b, abs=0.005)
    assert abs(bias["cx +1 px B"][0]) == pytest.approx(per_px, rel=0.2)
    toe_px = f * math.radians(0.05)
    assert abs(bias["toe 0.05 deg"][0]) == pytest.approx(per_px * toe_px, rel=0.2)
    assert abs(bias["f A +0.1 %"][2]) < HLA_FOCAL_BIAS_MAX[(profile, distance_m)]
    # The VLA does not depend on the depth: less than 0.05 degrees for all of them.
    assert all(abs(v[1]) < 0.05 for v in bias.values())


def test_the_position_module_does_not_import_qt():
    code = (
        "import sys\n"
        "import flopshot.analysis.position\n"
        "qt = ('PySide6', 'shiboken6', 'pyqtgraph')\n"
        "bad = [m for m in sys.modules if m.split('.')[0] in qt]\n"
        "assert not bad, bad\n"
    )
    subprocess.run([sys.executable, "-c", code], check=True)
