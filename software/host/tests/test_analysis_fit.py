"""Tests of the fit, the reference and the first quality step (vision-design.md sections 8.4, 8.5,
8.8 and 10; task V4-T4, issue #86).

- Exactness: the exact positions of the synthetic truth (``associate_rig``) over the range of
  the shots (5 m/s to 80 m/s, VLA 0 to 45 degrees, HLA -15 to 15 degrees, both profiles, 0.5 m
  and 0.7 m) give the shot values and the launch time of the truth. A slow chip shows that the
  model needs gravity. Air drag (not in the model) gives a small, known bias.
- The worked example of vision-frames.md section 11.1.
- Monte Carlo: 0.25 px of noise on the perfect observations, the position step and the fit:
  the normalised error of the ball speed, the VLA, the HLA and the launch time against the
  reported uncertainty, both profiles at 0.5 m and 0.7 m.
- No ball at rest, the outlier rule, the rejections, one camera, an ambiguous association,
  values that are not finite: a defined result, no exception.
- The value status of section 10.3 and the confidence ``c_u`` of section 10.4.

The tests use the truth only to judge the result. The run prints the measured numbers
(``pytest -s``).
"""

from __future__ import annotations

import math
from dataclasses import replace

import associate_rig as rig
import numpy as np
import pytest
from test_analysis_position import _association

from flopshot.analysis.fit import NOMINAL_R_UNIT_FIXTURE, fit, nominal_r_unit_fixture
from flopshot.analysis.position import position
from flopshot.analysis.quality import (
    FLAG_NAMES,
    LIMITS,
    PATH_MISSES_REST,
    examined_flags,
    flags_of,
    quality,
    shot_value,
    with_flags,
)
from flopshot.analysis.reference import reference
from flopshot.analysis.settings import AnalysisSettings
from flopshot.analysis.types import (
    SHOT_KEYS,
    Association,
    BallAtRest,
    BallFit,
    BallPosition,
    BallPositions,
    Flash,
    RadarValues,
)
from flopshot.synth.flight import DragModel
from flopshot.synth.sets import profiles
from flopshot.synth.shot import shot_truth

SIGMA_M = 1e-4  # the covariance of the exact positions: 0.1 mm on each axis


# ---------------------------------------------------------------- helpers


def _shot(profile: str, distance_m: float, speed: float, vla: float, hla: float, **kw):
    prof = profiles.PROFILES[profile]
    return rig.Shot(
        profile,
        distance_m,
        speed,
        vla,
        hla,
        kw.get("first_after_us", 700.0),
        prof.before,
        dist=kw.get("dist", (0.0, 0.0, 0.0, 0.0, 0.0)),
    )


def _pos(flash: int, t_us: float, p, cov=None, frame: int = 0) -> BallPosition:
    return BallPosition(
        flash=flash,
        t_us=float(t_us),
        p_unit_m=np.asarray(p, dtype=np.float64),
        p_unit_cov=np.eye(3) * SIGMA_M**2 if cov is None else np.asarray(cov),
        method="stereo",
        reprojection_px=0.0,
        frame=frame,
    )


def _rest(p, cov=None) -> BallAtRest:
    return BallAtRest(
        p_unit_m=np.asarray(p, dtype=np.float64),
        p_unit_cov=np.eye(3) * SIGMA_M**2 if cov is None else np.asarray(cov),
        p_fixture_m=None,
        status="measured",
        method="stereo",
        circles={"a": None, "b": None},
        flashes_at_rest=None,
    )


def _exact_positions(t, *, rest: bool = True, method: str = "stereo") -> BallPositions:
    """The exact positions of each moving flash of the truth and of the ball at rest."""
    moving = tuple(
        replace(_pos(f.flash.flash, f.flash.t_us, f.p_unit_m), method=method)
        for f in t.flashes
        if not f.at_rest
    )
    at_rest = _rest(t.shot.p0_unit_m(t.geometry)) if rest else None
    return BallPositions(
        moving=moving,
        at_rest=at_rest,
        method=method,
        radius_camera="a" if method == "radius" else None,
    )


def _truth_drag(shot: rig.Shot):
    """``associate_rig.truth`` with the air drag of assumption A10 in the flight."""
    prof, r, g, cal, session = rig.rig(shot.profile, shot.distance_m, shot.scale, shot.dist)
    t, _, _, _ = rig.truth(shot)
    spec = replace(t.shot, drag=DragModel())
    after = prof.count - prof.before
    pat = profiles.pattern(
        prof, rig.LAUNCH_US, shot.first_after_us, before=shot.before, after=after
    )
    return shot_truth(spec, g, r, pat), session


def _errors(ball_fit, angles, t):
    """(speed error %, VLA error deg, HLA error deg, launch error us)."""
    s = t.shot
    return (
        100.0 * (ball_fit.ball_speed_mps - s.ball_speed_mps) / s.ball_speed_mps,
        angles.vla_deg - s.vla_deg,
        angles.hla_deg - s.hla_deg,
        None if ball_fit.launch_us is None else ball_fit.launch_us - rig.LAUNCH_US,
    )


# ---------------------------------------------------------------- exactness

RANGE = [
    # (speed, VLA, HLA): driver, irons, wedges, slow chips (gravity matters), the corners.
    (80.0, 10.0, 2.0),
    (75.0, 0.0, -15.0),
    (60.0, 18.0, 15.0),
    (40.0, 30.0, -6.0),
    (25.0, 45.0, 10.0),
    (12.0, 40.0, 0.0),
    (5.0, 45.0, -15.0),
    (5.0, 0.0, 15.0),
]
EXACT_CASES = [
    pytest.param(p, d, *v, id=f"{p}-{d}m-{v[0]:g}-{v[1]:g}-{v[2]:g}")
    for p in ("default", "study", "study-7")
    for d in (0.5, 0.7)
    for v in RANGE
]


@pytest.mark.parametrize(("profile", "distance_m", "speed", "vla", "hla"), EXACT_CASES)
def test_exact_positions_give_the_exact_values_and_launch_time(
    profile, distance_m, speed, vla, hla
):
    t, flashes, _, session = rig.truth(_shot(profile, distance_m, speed, vla, hla))
    pos = _exact_positions(t)
    f = fit(
        pos,
        session.R_unit_fixture[:, 2],
        R_unit_fixture=session.R_unit_fixture,
        flashes=flashes,
    )
    assert f.ok and f.gravity and f.method == "stereo"
    assert f.n_positions == len(pos.moving) and f.removed == ()
    a = reference(f, session)
    assert a is not None and a.orientation_source == "session_calibration"
    e_speed, e_vla, e_hla, e_launch = _errors(f, a, t)
    assert abs(e_speed) < 1e-7
    assert abs(e_vla) < 1e-6 and abs(e_hla) < 1e-6
    assert abs(e_launch) < 1e-3  # us
    assert f.t0_us == f.launch_us
    np.testing.assert_allclose(f.p_unit_m, t.shot.p0_unit_m(t.geometry), atol=1e-9)
    assert f.chi2_per_dof is None or f.chi2_per_dof < 1e-9
    # The evidence: the path goes through the ball at rest; the flashes before the launch.
    assert f.checks.rest_miss_m < 1e-9
    assert f.checks.flashes_before_launch == profiles.PROFILES[profile].before
    assert f.checks.flashes_skipped == 0
    assert f.checks.launch_lead_us == pytest.approx(700.0, abs=1e-3)
    assert f.launch_sigma_us > 0.0 and f.ball_speed_sigma_mps > 0.0


@pytest.mark.parametrize("profile", ["study", "study-7"])
def test_a_slow_chip_needs_gravity_in_the_model(profile):
    t, _, _, session = rig.truth(_shot(profile, 0.5, 5.0, 45.0, 0.0))
    pos = _exact_positions(t)
    with_g = reference(fit(pos, session.R_unit_fixture[:, 2]), session)
    without = fit(pos, None)
    assert not without.gravity
    no_g = reference(without, session)
    e_with = abs(with_g.vla_deg - 45.0)
    e_without = abs(no_g.vla_deg - 45.0)
    print(
        f"\n{profile} slow chip 5 m/s 45 deg: VLA error {e_with:.2e} deg with gravity, "
        f"{e_without:.3f}"
    )
    assert e_with < 1e-6
    # Gravity changes the slope in the time of the moving images: 8.75 ms (8 flashes, 6 after
    # the impact, 1750 us apart) or 8.0 ms (7 flashes, 5 after the impact, 2000 us apart).
    assert e_without > 0.2


@pytest.mark.parametrize("profile", ["default", "study"])
def test_air_drag_gives_a_small_known_bias_that_the_uncertainty_includes(profile):
    """Air drag is not in the model (section 8.4 step 7). With the drag of assumption A10 the
    speed comes out a little low; the bias is far inside the limit of 1 %. The fit adds the
    predicted bias to the uncertainty of the speed (``drag_k_per_m``): the predicted bias
    agrees with the bias of a flight integrated with drag, and the error is inside the
    reported uncertainty."""
    t, session = _truth_drag(_shot(profile, 0.7, 80.0, 10.0, 0.0))
    f = fit(_exact_positions(t), session.R_unit_fixture[:, 2], scale_sigma_ratio=0.0)
    a = reference(f, session)
    e_speed, e_vla, e_hla, e_launch = _errors(f, a, t)
    sigma_pct = 100.0 * f.ball_speed_sigma_mps / f.ball_speed_mps
    print(
        f"\n{profile} drag at 80 m/s: speed {e_speed:+.3f} %, VLA {e_vla:+.4f} deg; predicted "
        f"bias {100 * f.drag_sigma_ratio:.3f} %, reported sigma {sigma_pct:.3f} %"
    )
    assert -0.3 < e_speed < 0.0
    assert abs(e_vla) < 0.05 and abs(e_hla) < 0.01
    # The setting is the drag model of the synthetic flight (assumption A10).
    assert AnalysisSettings().drag_k_per_m == pytest.approx(DragModel().k_per_m, rel=1e-3)
    assert 100.0 * f.drag_sigma_ratio == pytest.approx(-e_speed, rel=0.2)
    assert abs(e_speed) <= 1.2 * sigma_pct
    # The term is along the velocity: the angle uncertainty does not change.
    plain = fit(
        _exact_positions(t),
        session.R_unit_fixture[:, 2],
        scale_sigma_ratio=0.0,
        settings=AnalysisSettings(drag_k_per_m=0.0),
    )
    assert plain.drag_sigma_ratio == 0.0
    assert plain.ball_speed_sigma_mps < f.ball_speed_sigma_mps
    assert reference(plain, session).vla_fit_sigma_deg == pytest.approx(a.vla_fit_sigma_deg)


def test_the_scale_uncertainty_of_the_calibration_goes_into_the_speed_only():
    """Section 8.4: a relative scale uncertainty s of the calibration adds s x speed to the
    uncertainty of the speed, not to the angles. ``None`` (not known) is not 0: the speed is
    then ``estimated`` at best (cause ``calibration_scale_not_known``)."""
    t, _, _, session = rig.truth(_shot("study", 0.7, 60.0, 12.0, 2.0))
    pos = _exact_positions(t)
    level = session.R_unit_fixture[:, 2]
    exact = fit(pos, level, scale_sigma_ratio=0.0)
    wide = fit(pos, level, scale_sigma_ratio=0.01)
    unknown = fit(pos, level)
    assert exact.scale_sigma_ratio == 0.0 and unknown.scale_sigma_ratio is None
    total = math.sqrt(exact.ball_speed_sigma_mps**2 + (0.01 * wide.ball_speed_mps) ** 2)
    assert wide.ball_speed_sigma_mps == pytest.approx(total, rel=1e-6)
    assert wide.ball_speed_fit_sigma_mps == pytest.approx(exact.ball_speed_fit_sigma_mps)
    a_exact, a_wide = reference(exact, session), reference(wide, session)
    assert a_wide.vla_fit_sigma_deg == pytest.approx(a_exact.vla_fit_sigma_deg, rel=1e-6)
    assert a_wide.hla_fit_sigma_deg == pytest.approx(a_exact.hla_fit_sigma_deg, rel=1e-6)
    assert quality(None, pos, exact, a_exact).values["ball_speed_mps"].status == "measured"
    # 1 % of scale uncertainty is more than the measured limit of 0.5 %.
    assert quality(None, pos, wide, a_wide).values["ball_speed_mps"].status == "estimated"
    q = quality(None, pos, unknown, reference(unknown, session))
    assert q.values["ball_speed_mps"].status == "estimated"
    assert q.values["vla_deg"].status == "measured"
    assert [c.name for c in q.causes] == ["calibration_scale_not_known"]
    # A bad value is not known, not 0.
    for bad in (float("nan"), -0.01, float("inf")):
        assert fit(pos, level, scale_sigma_ratio=bad).scale_sigma_ratio is None


def test_the_worked_example_of_vision_frames_gives_its_angles():
    """vision-frames.md section 11.1: v_unit (63.8667, -12.3333, -1.6) m/s with the session
    calibration of the example gives 65.07 m/s, VLA 12.01 degrees, HLA 2.50 degrees. Without
    a session calibration the nominal orientation adds 3 degrees of uncertainty."""
    v = np.array([63.8667, -12.3333, -1.6])
    r = np.array(
        [
            [0.998477, -0.052336, 0.017428],
            [0.008101, -0.173410, -0.984816],
            [0.054564, 0.983458, -0.172722],
        ]
    )
    session = rig.rig("study", 0.7, 1.0, (0.0,) * 5)[4]
    session = replace(session, R_unit_fixture=r, aim_sigma_deg=0.1, level_sigma_deg=0.1)
    f = BallFit(
        t0_us=0.0,
        p_unit_m=np.zeros(3),
        v_unit_mps=v,
        v_unit_cov=np.eye(3) * 0.01,
        ball_speed_mps=float(np.linalg.norm(v)),
        ball_speed_sigma_mps=0.1,
        launch_us=None,
        launch_sigma_us=None,
        n_positions=3,
        removed=(),
        chi2_per_dof=1.0,
        gravity=False,
        status="ok",
        method="stereo",
    )
    a = reference(f, session)
    assert a.orientation_source == "session_calibration"
    assert a.session_calibration_id == session.session_calibration_id
    assert f.ball_speed_mps == pytest.approx(65.07, abs=0.005)
    assert a.vla_deg == pytest.approx(12.01, abs=0.005)
    assert a.hla_deg == pytest.approx(2.50, abs=0.005)
    np.testing.assert_allclose(a.v_target_mps, [63.5822, -2.7773, 13.5355], atol=1e-4)
    assert a.vla_sigma_deg == pytest.approx(math.hypot(a.vla_fit_sigma_deg, 0.1))
    # A session calibration with the status "fail" does not apply: the nominal orientation.
    a = reference(f, replace(session, status="fail"))
    assert a.orientation_source == "nominal" and a.session_calibration_id is None
    np.testing.assert_allclose(a.v_target_mps, NOMINAL_R_UNIT_FIXTURE.T @ v)
    # The nominal orientation adds 3 degrees of level uncertainty (section 8.5). The aim of the
    # nominal orientation is not known (review of task V4-T4): the HLA has no uncertainty.
    assert a.vla_sigma_deg == pytest.approx(math.hypot(a.vla_fit_sigma_deg, 3.0))
    assert a.hla_deg is not None and a.hla_sigma_deg is None
    # With a known spread of the aim (a setting), the formula of section 8.5 step 4.
    a = reference(f, None, AnalysisSettings(nominal_aim_sigma_deg=3.0))
    tilt = 3.0 * math.tan(math.radians(a.vla_deg))
    assert a.hla_sigma_deg == pytest.approx(math.sqrt(a.hla_fit_sigma_deg**2 + 9.0 + tilt**2))


# ---------------------------------------------------------------- Monte Carlo

#: The two study profiles: ``study`` (8 flashes, 1750 us) and ``study-7`` (7 flashes, 2000 us);
#: the choice is open (vision-design.md section 5.1, issue #190).
MC_CASES = [(p, d) for p in ("default", "study", "study-7") for d in (0.5, 0.7)]
MC_SHOTS = 160


def _monte_carlo(profile: str, distance_m: float, shots: int, seed: int):
    """Shots over the range of the design (``associate_rig.draw_shot`` at one distance) with
    0.25 px of noise on the perfect observations: the errors and the reported sigmas."""
    rng = np.random.default_rng([seed, round(distance_m * 10), len(profile)])
    out = []
    for _ in range(shots):
        shot = replace(rig.draw_shot(rng, profile), distance_m=distance_m)
        t, flashes, cal, session = rig.truth(shot)
        pos = position(_association(t, cal, rng=rng, noise=0.25), cal, session)
        if pos.method != "stereo":
            continue
        f = fit(
            pos,
            session.R_unit_fixture[:, 2],
            R_unit_fixture=session.R_unit_fixture,
            flashes=flashes,
        )
        if not f.ok or f.launch_us is None:
            continue
        a = reference(f, session)
        e = _errors(f, a, t)
        # The parts of the uncertainty from the fit only: the synthetic flight has no air drag
        # and the synthetic calibration is exact (the total also has the drag term).
        s = (
            100.0 * f.ball_speed_fit_sigma_mps / t.shot.ball_speed_mps,
            a.vla_fit_sigma_deg,
            a.hla_fit_sigma_deg,
            f.launch_sigma_us,
        )
        out.append((*e, *s))
    return np.array(out)


@pytest.mark.parametrize(
    ("profile", "distance_m"), MC_CASES, ids=[f"{p}-{d}m" for p, d in MC_CASES]
)
def test_the_reported_uncertainty_agrees_with_the_error(profile, distance_m):
    v = _monte_carlo(profile, distance_m, MC_SHOTS, 86)
    assert len(v) >= 0.8 * MC_SHOTS
    err, sig = v[:, :4], v[:, 4:]
    z = err / sig
    p95 = np.percentile(np.abs(err), 95, axis=0)
    print(
        f"\n{profile} {distance_m} m, {len(v)} shots, 0.25 px: 95th percentile of |error| "
        f"speed {p95[0]:.3f} %, VLA {p95[1]:.3f} deg, HLA {p95[2]:.3f} deg, launch "
        f"{p95[3]:.2f} us; normalised error mean {np.round(z.mean(axis=0), 2)}, "
        f"sd {np.round(z.std(axis=0), 2)} (speed, VLA, HLA, launch)"
    )
    # The reported uncertainty tells the real error: sd of the normalised error 1 (+-20 %).
    assert np.all(np.abs(z.std(axis=0) - 1.0) < 0.2)
    assert np.all(np.abs(z.mean(axis=0)) < 0.25)
    # The 95th percentile of the error against the prediction of the error model: 1.96 x the
    # RMS of the reported sigma, with a margin of 35 % for the sampling of 160 shots (the
    # largest ratio over the seeds 86, 1 and 2 is 1.25). Not the milestone number: the default
    # profile at 0.7 m is predicted at 0.7 % to 0.8 % for the speed, near the milestone 1 %.
    predicted = 1.96 * np.sqrt(np.mean(sig**2, axis=0))
    print(f"predicted 95th percentile {np.round(predicted, 3)}")
    assert np.all(p95[:3] < 1.35 * predicted[:3])
    # The study profile is predicted far inside the milestone limits (1 %, 0.5 degrees): it
    # must meet them. The default profile does not for the HLA (section 9.4: 2 images after
    # the impact, 0.10 m).
    if profile in ("study", "study-7"):
        assert p95[0] < 1.0 and p95[1] < 0.5 and p95[2] < 0.5


# ---------------------------------------------------------------- special cases


def test_without_a_ball_at_rest_the_fit_gives_values_and_no_launch_time():
    t, flashes, _, session = rig.truth(_shot("study", 0.5, 60.0, 12.0, 2.0))
    pos = _exact_positions(t, rest=False)
    f = fit(pos, session.R_unit_fixture[:, 2], flashes=flashes, scale_sigma_ratio=0.0)
    assert f.ok and f.launch_us is None and f.launch_sigma_us is None
    assert f.t0_us == pos.moving[0].t_us
    assert f.checks.rest_miss_m is None and f.checks.flashes_before_launch is None
    a = reference(f, session)
    # The velocity at the first position: only gravity changes it (a few mm/s).
    assert a.vla_deg == pytest.approx(12.0, abs=0.01)
    assert f.ball_speed_mps == pytest.approx(60.0, rel=1e-4)
    q = quality(None, pos, f, a)
    assert q.values["ball_speed_mps"].status == "measured"


def test_a_position_far_from_the_path_is_removed():
    t, _, _, session = rig.truth(_shot("study", 0.7, 50.0, 20.0, 0.0))
    pos = _exact_positions(t)
    moved = list(pos.moving)
    moved[2] = replace(moved[2], p_unit_m=moved[2].p_unit_m + np.array([0.0, 0.003, 0.0]))
    f = fit(replace(pos, moving=tuple(moved)), session.R_unit_fixture[:, 2])
    assert f.ok and f.removed == (moved[2].flash,)
    assert f.n_positions == len(moved) - 1
    a = reference(f, session)
    assert abs(a.vla_deg - 20.0) < 1e-6


def test_two_bad_positions_reject_the_fit_with_the_chi2_reason():
    t, _, _, session = rig.truth(_shot("study", 0.7, 50.0, 20.0, 0.0))
    pos = _exact_positions(t)
    moved = list(pos.moving)
    for k, d in ((1, 0.004), (3, -0.004)):
        moved[k] = replace(moved[k], p_unit_m=moved[k].p_unit_m + np.array([0.0, d, 0.0]))
    f = fit(replace(pos, moving=tuple(moved)), session.R_unit_fixture[:, 2])
    assert f.status == "rejected" and f.reason == "chi2" and not f.ok
    assert len(f.removed) == 1 and f.chi2_per_dof > 9.0
    q = quality(None, pos, f, reference(f, session))
    assert all(v.status == "none" for v in q.values.values()) and q.result == "failed"


def test_three_positions_do_not_remove_an_outlier():
    t, _, _, session = rig.truth(_shot("default", 0.5, 50.0, 20.0, 0.0))
    pos = _exact_positions(t)
    assert len(pos.moving) <= 3
    f = fit(pos, session.R_unit_fixture[:, 2])
    assert f.ok and f.removed == ()


def _line(speed_mps: float, direction, n: int = 4) -> BallPositions:
    d = np.asarray(direction, dtype=np.float64)
    d /= np.linalg.norm(d)
    moving = tuple(
        _pos(k + 1, 1000.0 * k, np.array([0.0, 0.0, 0.7]) + d * speed_mps * 1e-3 * k)
        for k in range(n)
    )
    return BallPositions(moving, None, "stereo", None)


@pytest.mark.parametrize(
    ("speed", "direction", "reason"),
    [
        (100.0, (1.0, 0.0, 0.0), "speed"),
        (2.0, (1.0, 0.0, 0.0), "speed"),
        (50.0, (-1.0, 0.0, 0.0), "direction"),  # backward
        (50.0, (0.3, 0.0, -1.0), "direction"),  # toward the unit (nominal: -Z unit is +Y target)
        (50.0, (0.3, 0.0, 1.0), "direction"),  # away from the unit, 73 degrees
    ],
)
def test_impossible_speeds_and_directions_are_rejected(speed, direction, reason):
    f = fit(_line(speed, direction), None)
    assert f.status == "rejected" and f.reason == reason
    assert quality(None, _line(speed, direction), f, reference(f, None)).result == "failed"


def test_a_side_angle_inside_60_degrees_is_accepted():
    f = fit(_line(50.0, (1.0, 0.0, 0.5)), None)  # 26.6 degrees
    assert f.ok


@pytest.mark.parametrize(
    "bad",
    ["nan_p", "inf_cov", "zero_cov", "negative_cov", "nan_t", "bad_shape", "none_values"],
)
def test_bad_positions_are_not_used_and_give_no_exception(bad):
    pos = _line(50.0, (1.0, 0.0, 0.2), n=4)
    p = pos.moving[1]
    p = {
        "nan_p": replace(p, p_unit_m=np.array([np.nan, 0.0, 0.0])),
        "inf_cov": replace(p, p_unit_cov=np.full((3, 3), np.inf)),
        "zero_cov": replace(p, p_unit_cov=np.zeros((3, 3))),
        "negative_cov": replace(p, p_unit_cov=-np.eye(3)),
        "nan_t": replace(p, t_us=float("nan")),
        "bad_shape": replace(p, p_unit_m=np.zeros(5)),
        "none_values": replace(p, p_unit_m=None, p_unit_cov=None),
    }[bad]
    moving = (pos.moving[0], p, *pos.moving[2:])
    f = fit(replace(pos, moving=moving), None)
    assert f.ok and f.removed == (p.flash,) and f.n_positions == 3


@pytest.mark.parametrize("n", [0, 1])
def test_fewer_than_two_positions_give_no_fit(n):
    pos = _line(50.0, (1.0, 0.0, 0.0), n=max(n, 1))
    pos = replace(pos, moving=pos.moving[:n])
    f = fit(pos, np.array([0.0, 1.0, 0.0]))
    assert f.status == "none" and f.reason == "few_positions" and f.v_unit_mps is None
    assert reference(f, None) is None
    q = quality(None, pos, f, None)
    assert q.result == "failed" and set(q.values) == set(SHOT_KEYS)


def test_positions_at_one_time_give_a_singular_fit():
    pos = _line(50.0, (1.0, 0.0, 0.0), n=3)
    pos = replace(pos, moving=tuple(replace(p, t_us=5.0) for p in pos.moving))
    f = fit(pos, None)
    assert f.status == "none" and f.reason == "singular"


def test_a_bad_level_or_orientation_gives_no_gravity_and_no_exception():
    pos = _line(50.0, (1.0, 0.0, 0.2))
    for level in (np.zeros(3), np.array([np.nan, 1.0, 0.0])):
        f = fit(pos, level, R_unit_fixture=np.full((3, 3), np.nan))
        assert f.ok and not f.gravity


def test_a_ball_at_rest_on_the_path_line_of_a_stopped_ball_gives_no_exception():
    pos = _line(50.0, (1.0, 0.0, 0.0))
    rest = _rest(pos.moving[0].p_unit_m, np.full((3, 3), np.nan))
    f = fit(replace(pos, at_rest=rest), None)
    assert f.ok and f.launch_us is None
    # A ball at rest with the status "none" is not used.
    f = fit(replace(pos, at_rest=replace(_rest(np.zeros(3)), status="none")), None)
    assert f.ok and f.launch_us is None


def test_the_flash_checks_count_the_flashes_before_the_launch():
    t, flashes, _, session = rig.truth(_shot("study", 0.7, 60.0, 12.0, 2.0))
    pos = _exact_positions(t)
    # Without the first moving position: one flash between the launch and the first position.
    f = fit(replace(pos, moving=pos.moving[1:]), session.R_unit_fixture[:, 2], flashes=flashes)
    assert f.checks.flashes_before_launch == 2 and f.checks.flashes_skipped == 1
    # The microphone (impact time) and the radar ball speed as independent evidence.
    impact = rig.LAUNCH_US - AnalysisSettings().contact_half_us + 20.0
    radar = RadarValues(ball_speed_mps=59.0, ball_speed_sigma_mps=0.5)
    f = fit(pos, session.R_unit_fixture[:, 2], flashes=flashes, mic_impact_us=impact, radar=radar)
    assert f.checks.mic_launch_difference_us == pytest.approx(-20.0, abs=1e-3)
    assert f.checks.radar_ball_difference == pytest.approx(1.0 / 59.0, rel=1e-6)
    assert f.checks.radar_ball_z > 0.0


# ---------------------------------------------------------------- what the checks can find
#
# The cases of the review of task V4-T4 (probe ``p3_honesty.py``): a wrong flash number, a
# wrong spacing, a merged first image, a moving image as the ball at rest. The positions are
# the truth circles with 0.25 px of noise through the position step. The associate step gives
# ``flashes_at_rest`` from the brightness of the ball at rest: the tests set the count of the
# truth (the helper ``_association`` always gives 1). Each case is caught (the speed and the
# launch time are not ``measured``) or a known gap (the test name says it, and the test
# asserts the behaviour of today).

#: (profile, distance, speed, VLA, HLA) of the probe. The probe used the 7-flash pattern (now
#: ``study-7``); the cases run on the two study profiles (issue #190).
HONESTY_SHOTS = {
    "study-0.7": ("study", 0.7, 60.0, 12.0, 3.0),
    "default-0.5": ("default", 0.5, 60.0, 12.0, 3.0),
    "study-0.5": ("study", 0.5, 30.0, 30.0, -4.0),
    "study-7-0.7": ("study-7", 0.7, 60.0, 12.0, 3.0),
    "study-7-0.5": ("study-7", 0.5, 30.0, 30.0, -4.0),
}
STUDY_CASES = ["study-0.7", "study-0.5", "study-7-0.7", "study-7-0.5"]


def _renumber(pos, tmap, numbers):
    moving = []
    for p, n in zip(pos.moving, numbers, strict=False):
        if n not in tmap:
            break
        moving.append(replace(p, flash=n, t_us=tmap[n]))
    return replace(pos, moving=tuple(moving))


def _shift(k):
    return lambda pos, tmap: _renumber(pos, tmap, [p.flash + k for p in pos.moving])


def _spacing_x2(pos, tmap):
    first = pos.moving[0].flash
    return _renumber(pos, tmap, [first + 2 * i for i in range(len(pos.moving))])


def _merged_first(pos, tmap):
    """The first moving position between the ball at rest and itself (a merged region)."""
    p = pos.moving[0]
    mid = 0.5 * (p.p_unit_m + pos.at_rest.p_unit_m)
    return replace(pos, moving=(replace(p, p_unit_m=mid), *pos.moving[1:]))


def _moving_as_rest(count):
    """The first moving image taken as the ball at rest; ``count``: its ``flashes_at_rest``
    (the brightness of one moving image gives 1; ``None``: the count of the true ball)."""

    def mutate(pos, tmap):
        p = pos.moving[0]
        rest = replace(pos.at_rest, p_unit_m=p.p_unit_m, p_unit_cov=p.p_unit_cov)
        if count is not None:
            rest = replace(rest, flashes_at_rest=count)
        return replace(pos, at_rest=rest, moving=pos.moving[1:])

    return mutate


def _honesty(case, mutate, *, mic=False, radar=False, lower_limit=False, count_range=None):
    """(fit, quality, true speed) of one case of the probe. ``count_range``: the
    ``Association.flashes_at_rest_range`` that the fit gets (``None``: no range)."""
    profile, distance_m, speed, vla, hla = HONESTY_SHOTS[case]
    prof = profiles.PROFILES[profile]
    t, flashes, cal, session = rig.truth(
        rig.Shot(profile, distance_m, speed, vla, hla, 700.0, prof.before)
    )
    pos = position(_association(t, cal, rng=np.random.default_rng(1), noise=0.25), cal, session)
    pos = replace(pos, at_rest=replace(pos.at_rest, flashes_at_rest=prof.before))
    pos = mutate(pos, {f.flash: f.t_us for f in flashes})
    kw = {}
    if mic:
        kw["mic_impact_us"] = rig.LAUNCH_US - AnalysisSettings().contact_half_us
    if radar:
        # A side radar sees most of the speed: 97 %, with 0.5 m/s of uncertainty.
        kw["radar"] = RadarValues(ball_speed_mps=0.97 * speed, ball_speed_sigma_mps=0.5)
    f = fit(
        pos,
        session.R_unit_fixture[:, 2],
        R_unit_fixture=session.R_unit_fixture,
        flashes=flashes,
        scale_sigma_ratio=0.0,
        rest_count_is_lower_limit=lower_limit,
        rest_count_range=count_range,
        **kw,
    )
    return f, quality(None, pos, f, reference(f, session)), speed


def _speed_error_pct(f, speed):
    return 100.0 * (f.ball_speed_mps - speed) / speed


def _causes(q):
    return [c.name for c in q.causes]


@pytest.mark.parametrize("case", sorted(HONESTY_SHOTS))
def test_a_correct_shot_passes_the_independent_checks(case):
    f, q, speed = _honesty(case, lambda pos, tmap: pos, mic=True, radar=True)
    c = f.checks
    assert f.ok and abs(_speed_error_pct(f, speed)) < 0.1
    assert c.launch_window_z == 0.0 and c.launch_outside_window is False
    assert abs(c.mic_launch_z) < 1.0 and c.mic_contradiction is False
    # 3 % below the radar is inside the 5 % of the rule of radar_disagrees.
    assert c.radar_contradiction is False
    assert 0.0 < c.launch_lead_us < c.flash_period_us and c.launch_lead_z > 3.0
    assert q.values["ball_speed_mps"].status == "measured" and q.launch_status == "measured"
    assert q.causes == ()


@pytest.mark.parametrize(
    ("case", "k"),
    [("study-0.7", 1), ("study-0.7", -1), ("default-0.5", -1), ("study-0.5", -1)]
    + [("study-7-0.7", 1), ("study-7-0.7", -1), ("study-7-0.5", -1)],
)
def test_a_flash_number_shift_of_one_is_caught_by_the_launch_window(case, k):
    """The speed is correct, but the launch time is wrong by one period: the launch is then
    outside the window between the last flash at rest and the next flash."""
    f, q, speed = _honesty(case, _shift(k))
    assert f.ok and abs(_speed_error_pct(f, speed)) < 0.1
    assert f.checks.launch_outside_window is True and f.checks.launch_window_z > 100.0
    # The geometry does not see it: the path in space is the same.
    good, _, _ = _honesty(case, lambda pos, tmap: pos)
    assert f.checks.rest_miss_m == pytest.approx(good.checks.rest_miss_m, rel=1e-6)
    assert q.values["ball_speed_mps"].status == "estimated" and q.launch_status == "estimated"
    assert _causes(q) == ["launch_outside_window"]


@pytest.mark.parametrize("case", ["study-0.7", "study-7-0.7"])
def test_the_microphone_catches_a_shift_of_one_flash(case):
    # A shift of one flash moves the launch time by one flash period. The microphone sees it
    # with z = period / hypot(launch sigma, impact sigma): 5.8 for the 1750 us of the study
    # profile, 6.7 for the 2000 us of ``study-7``, more than the limit ``mic_launch_z_max`` (3).
    f, q, _ = _honesty(case, _shift(1), mic=True)
    s = AnalysisSettings()
    period = profiles.PROFILES[HONESTY_SHOTS[case][0]].period_us
    expected = period / math.hypot(f.launch_sigma_us, s.impact_sigma_us)
    assert f.checks.mic_contradiction is True
    assert f.checks.mic_launch_z == pytest.approx(expected, rel=0.02)
    assert f.checks.mic_launch_z > 1.5 * s.mic_launch_z_max
    assert "mic_disagrees" in _causes(q) and q.launch_status == "estimated"


@pytest.mark.parametrize("case", STUDY_CASES)
def test_known_gap_a_spacing_error_without_the_radar_is_measured(case):
    """Images of the flashes 3, 4, 5 numbered 3, 5, 7: the speed is 50 % low, the launch is
    still inside its window (the lead doubles, 0.7 ms to 1.4 ms, less than the period: 1.75 ms
    of the profile ``study``, 2 ms of ``study-7``) and the path in space is correct
    (``rest_miss_m`` is normal). Without the radar and with a launch error (0.7 ms) of less
    than 3 sigma of the microphone (0.3 ms) nothing finds it: the gap of section 8.4."""
    f, q, speed = _honesty(case, _spacing_x2, mic=True)
    assert _speed_error_pct(f, speed) < -49.0
    assert f.checks.launch_outside_window is False and f.checks.flashes_skipped == 0
    assert f.checks.rest_miss_m < 0.002
    assert f.checks.mic_contradiction is False and abs(f.checks.mic_launch_z) < 3.0
    assert q.values["ball_speed_mps"].status == "measured"


@pytest.mark.parametrize("case", STUDY_CASES)
def test_the_radar_catches_a_spacing_error(case):
    f, q, speed = _honesty(case, _spacing_x2, radar=True)
    assert _speed_error_pct(f, speed) < -49.0
    assert f.checks.radar_contradiction is True and f.checks.radar_ball_z < -20.0
    assert q.values["ball_speed_mps"].status == "estimated" and "radar_disagrees" in _causes(q)


def test_known_gap_a_merged_first_image_without_the_radar_is_measured():
    """The default profile (2 moving positions): the first position halfway to the ball at
    rest gives a speed 23 % high, a path through the ball at rest and a launch inside its
    window. With 2 positions there is no residual. Only the radar finds it: the ball speed of
    2 positions that contradicts the radar has no value (issue #415)."""
    f, q, speed = _honesty("default-0.5", _merged_first, mic=True)
    assert _speed_error_pct(f, speed) > 20.0
    assert f.chi2_per_dof is None and f.checks.launch_outside_window is False
    assert f.checks.mic_contradiction is False
    assert q.values["ball_speed_mps"].status == "measured"
    f, q, _ = _honesty("default-0.5", _merged_first, radar=True)
    assert f.checks.radar_contradiction is True
    assert q.values["ball_speed_mps"].status == "none"
    assert {"spacing_ambiguous", "radar_disagrees"} <= set(_causes(q))


@pytest.mark.parametrize(
    ("case", "outcome"),
    [
        ("study-0.7", "rejected"),
        ("study-0.5", "removed"),
        ("study-7-0.7", "rejected"),
        ("study-7-0.5", "rejected"),
    ],
)
def test_a_merged_first_image_with_more_positions_is_rejected_by_the_residual(case, outcome):
    """With 4 or more positions the residual finds the merged first position: the fit is
    rejected (chi2), or, with enough positions after it (the 8 flashes of the study profile
    give 6 positions at 0.5 m in this case), the outlier step removes the merged position and
    the speed of the other positions is correct. Measured over 150 shots of the fuzz at each
    distance (study profile, 0.5 m / 0.7 m): rejected 90 / 70, merged position removed 40 / 61
    (no speed error above 1 %), kept 17 / 18 (the largest speed error 0.42 % / 0.52 %). The
    review of pull request #187, 300 shots at each distance: kept 34 / 43, of them 33 / 42 with
    a ``measured`` speed, the largest speed error 0.26 % / 0.70 %. Thus a merged first image
    that the fit keeps gives a ``measured`` speed with an error up to about 0.7 %: inside the
    limit of 1 %, but not by design (vision-design.md section 9.10). The first image is then
    near the ball at rest: the merge moves it little."""
    f, q, speed = _honesty(case, _merged_first)
    if outcome == "rejected":
        assert f.status == "rejected" and f.reason == "chi2" and q.result == "failed"
    else:
        first = profiles.PROFILES[HONESTY_SHOTS[case][0]].before  # the first flash after it
        assert f.ok and f.removed == (first,) and f.n_positions >= 4
        assert abs(_speed_error_pct(f, speed)) < 0.1


@pytest.mark.parametrize("case", STUDY_CASES)
def test_a_moving_image_taken_as_the_ball_at_rest_is_caught_by_the_launch_window(case):
    """The brightness of a moving image is that of one flash: ``flashes_at_rest`` 1. The
    launch (at the time of that image) is then one period after the window."""
    f, q, _ = _honesty(case, _moving_as_rest(1))
    assert f.checks.launch_outside_window is True
    assert q.launch_status == "estimated" and "launch_outside_window" in _causes(q)


@pytest.mark.parametrize("case", STUDY_CASES)
def test_known_gap_a_moving_image_as_the_ball_at_rest_with_the_true_count_is_measured(case):
    """If the count of the flashes at rest is the true count (2), the launch time (0.7 ms
    late, at the time of the first moving image) is at the end of the window: the check does
    not find it, and the microphone gives only 2.3 sigma. The speed is correct."""
    f, q, speed = _honesty(case, _moving_as_rest(None), mic=True)
    assert abs(_speed_error_pct(f, speed)) < 0.1
    assert f.checks.launch_outside_window is False and f.checks.mic_contradiction is False
    assert q.launch_status == "measured"


def test_known_gap_with_a_saturated_ball_at_rest_a_late_shift_is_not_caught():
    """A saturated ball at rest gives a lower limit of the flashes at rest: the window has no
    upper limit from the next flash. A shift of +1 then stays inside the window."""
    f, q, _ = _honesty("study-0.7", _shift(1), lower_limit=True)
    assert f.checks.launch_outside_window is False
    assert f.checks.launch_window_hi_us == f.residuals[0].t_us
    assert q.launch_status == "measured"
    # A shift of -1 is still caught (the lower limit of the window stays).
    f, _, _ = _honesty("study-0.7", _shift(-1), lower_limit=True)
    assert f.checks.launch_outside_window is True


def test_the_launch_window_is_the_union_over_the_range_of_the_count():
    """``Association.flashes_at_rest_range`` (k_lo, k_hi): the window is from the flash k_lo
    to the flash k_hi + 1. A range of one count gives the window of that count; the range
    replaces the lower-limit rule (the associate step puts a saturated ball at rest into the
    range)."""
    _, flashes, _, _ = rig.truth(rig.Shot("study", 0.7, 60.0, 12.0, 3.0, 700.0, 2))
    times = sorted(f.t_us for f in flashes)
    one, _, _ = _honesty("study-0.7", lambda pos, tmap: pos)
    same, _, _ = _honesty("study-0.7", lambda pos, tmap: pos, count_range=(2, 2))
    assert one.checks.launch_window_lo_us == same.checks.launch_window_lo_us == times[1]
    assert one.checks.launch_window_hi_us == same.checks.launch_window_hi_us
    wide, _, _ = _honesty("study-0.7", lambda pos, tmap: pos, count_range=(1, 3))
    assert wide.checks.launch_window_lo_us == times[0]
    # The flash 4 is after the first position: the first position limits the window.
    assert wide.checks.launch_window_hi_us == min(times[3], wide.residuals[0].t_us)
    assert wide.checks.launch_outside_window is False
    # The range replaces the lower-limit rule: an exact range keeps the upper limit.
    exact, _, _ = _honesty("study-0.7", _shift(1), lower_limit=True, count_range=(2, 2))
    assert exact.checks.launch_outside_window is True
    # A range of 0 to 0 (the launch before the first flash) has no lower limit.
    zero, _, _ = _honesty("study-0.7", lambda pos, tmap: pos, count_range=(0, 0))
    assert zero.checks.launch_window_lo_us is None and zero.checks.launch_window_hi_us == times[0]
    # A range that is not valid is not used: the window of the one count.
    for bad in ((3, 2), (-1, 2), (True, 2), ("a", 2)):
        f, _, _ = _honesty("study-0.7", lambda pos, tmap: pos, count_range=bad)
        assert f.checks.launch_window_lo_us == times[1]


def test_known_gap_a_shift_inside_the_range_of_the_count_is_not_caught():
    """With the range 2 to 3 (a count that is not certain) a shift of +1 puts the launch into
    the window of the count 3: the window does not find it. A shift of -1 is still caught."""
    f, q, _ = _honesty("study-0.7", _shift(1), count_range=(2, 3))
    assert f.checks.launch_outside_window is False and q.launch_status == "measured"
    f, _, _ = _honesty("study-0.7", _shift(-1), count_range=(2, 3))
    assert f.checks.launch_outside_window is True


def test_without_a_ball_at_rest_there_is_no_launch_window_and_no_launch_status():
    f, q, _ = _honesty("study-0.7", lambda pos, tmap: replace(pos, at_rest=None))
    assert f.launch_us is None and f.checks.launch_window_z is None
    assert q.values["ball_speed_mps"].status == "measured" and q.launch_status == "none"


def test_a_radius_contradiction_limits_the_values_of_the_fit():
    """Section 8.3: ``radius_contradiction`` of a position of the fit or of the ball at rest.
    The fit keeps the position (the stereo position does not use the radius); the values of
    the fit get the best status ``estimated``."""
    f0, q0, _ = _honesty("study-0.7", lambda pos, tmap: pos)

    def one(pos, tmap):
        moving = (replace(pos.moving[0], radius_contradiction=True), *pos.moving[1:])
        return replace(pos, moving=moving)

    f, q, _ = _honesty("study-0.7", one)
    assert f.checks.radius_contradictions == 1 and not f.checks.rest_radius_contradiction
    assert f.n_positions == f0.n_positions and f.ball_speed_mps == f0.ball_speed_mps
    for key in ("ball_speed_mps", "vla_deg", "hla_deg"):
        assert q0.values[key].status == "measured" and q.values[key].status == "estimated"
    assert q.launch_status == "estimated" and _causes(q) == ["radius_contradiction"]

    def rest(pos, tmap):
        return replace(pos, at_rest=replace(pos.at_rest, radius_contradiction=True))

    f, q, _ = _honesty("study-0.7", rest)
    assert f.checks.rest_radius_contradiction and f.checks.radius_contradictions == 0
    assert q.values["vla_deg"].status == "estimated" and _causes(q) == ["radius_contradiction"]


# ---------------------------------------------------------------- the nominal orientation

NOMINAL_CASES = [(p, d) for p in ("default", "study") for d in (0.5, 0.6, 0.7)]


@pytest.mark.parametrize(
    ("profile", "distance_m"), NOMINAL_CASES, ids=[f"{p}-{d}m" for p, d in NOMINAL_CASES]
)
def test_the_nominal_orientation_reports_an_honest_uncertainty(profile, distance_m):
    """Without a session calibration (section 8.5): the designed mounting of the unit from the
    pose of camera B. The study rig is placed as designed (the error is 0); the default rig of
    the synthetic model looks at a point 0.10 m past the ball (8 to 11 degrees of turn, 6 to 8
    degrees down). The VLA error is inside 3 reported sigma; the aim is not known, thus the
    HLA has no uncertainty and the status none, not a wrong ``estimated``."""
    _, _, _, cal, session = rig.rig(profile, distance_m, 1.0, (0.0,) * 5)
    nominal = nominal_r_unit_fixture(cal.R_unit_cam_b, cal.t_unit_cam_b)
    worst = 0.0
    for speed, vla, hla in RANGE:
        t, _, _, _ = rig.truth(_shot(profile, distance_m, speed, vla, hla))
        pos = _exact_positions(t)
        f = fit(pos, None, R_unit_fixture=nominal, scale_sigma_ratio=0.0)
        a = reference(f, None, nominal=nominal)
        assert f.ok and a.orientation_source == "nominal"
        error = a.vla_deg - vla
        worst = max(worst, abs(error) / a.vla_sigma_deg)
        assert abs(error) < 3.0 * a.vla_sigma_deg
        assert a.hla_sigma_deg is None
        q = quality(None, pos, f, a)
        assert q.values["hla_deg"].status == "none"
        assert q.values["vla_deg"].status == "estimated"
        if profile == "study":
            # The designed mounting is the orientation of the study rig: the same angles as
            # with the true orientation (the fit without gravity has its own small error).
            true = reference(f, session)
            assert abs(a.vla_deg - true.vla_deg) < 1e-6 and abs(a.hla_deg - true.hla_deg) < 1e-6
    print(f"\n{profile} {distance_m} m nominal: largest |VLA error| / sigma {worst:.2f}")


def test_the_nominal_orientation_of_parallel_cameras_is_that_of_vision_frames():
    np.testing.assert_allclose(
        nominal_r_unit_fixture(np.eye(3), np.array([0.10, 0.0, 0.0])), NOMINAL_R_UNIT_FIXTURE
    )
    for r, t in ((None, None), (np.full((3, 3), np.nan), np.zeros(3)), (np.eye(3), np.zeros(3))):
        assert nominal_r_unit_fixture(r, t) is NOMINAL_R_UNIT_FIXTURE
    # A baseline that does not go to the right in the image (a left-handed unit): not designed.
    assert nominal_r_unit_fixture(np.eye(3), np.array([-0.1, 0.0, 0.0])) is NOMINAL_R_UNIT_FIXTURE


# ---------------------------------------------------------------- the value status


def _beside_the_rest(miss_m: float, sigma_m: float = SIGMA_M, *, stream: bool):
    """A path at 20 m/s, and a ball at rest ``miss_m`` below it (the image Y axis is down)."""
    path = _line(20.0, (1.0, 0.0, 0.0))
    rest = _rest((-0.02, miss_m, 0.7), np.eye(3) * sigma_m**2)
    pos = replace(path, at_rest=rest)
    f = fit(pos, scale_sigma_ratio=0.0, stream=stream)
    angles = reference(f, None)
    q = quality(None, pos, f, angles)
    flags = flags_of(
        association=None,
        positions=pos,
        fit=f,
        angles=angles,
        club=None,
        session_calibration=None,
        movement=None,
        radar=None,
        settings=AnalysisSettings(),
    )
    return f, q, with_flags(q, flags, examined_flags(None, f))


@pytest.mark.parametrize("miss_mm", [14.0, 31.0, 59.0])
def test_a_path_that_misses_the_ball_at_rest_is_not_the_launch(miss_mm):
    """Issue #562, finding 2 of the review of pull request #570: the ball touched the mat after the
    launch, and the images show the movement after the bounce (shots 14, 21 and 22)."""
    f, q, final = _beside_the_rest(miss_mm * 1e-3, stream=True)
    assert f.ok and f.ball_speed_mps == pytest.approx(20.0)
    assert f.checks.rest_miss_m == pytest.approx(miss_mm * 1e-3, rel=0.01)
    assert f.checks.path_misses_rest is True and PATH_MISSES_REST in _causes(q)
    assert q.launch_status == "none"
    for key in ("ball_speed_mps", "vla_deg", "hla_deg"):
        assert q.values[key].status == "none" and q.values[key].value is None
    (flag,) = [x for x in final.flags if x.name == PATH_MISSES_REST]
    assert flag.keys == ("ball_speed_mps", "vla_deg", "hla_deg", "spin_rate_rpm", "spin_axis_deg")
    assert flag.value == pytest.approx(miss_mm, abs=0.2) and "not the launch" in flag.text
    assert final.examined == (*FLAG_NAMES, PATH_MISSES_REST)


@pytest.mark.parametrize(
    ("miss_mm", "sigma_m"),
    [(0.0, SIGMA_M), (4.0, SIGMA_M), (7.0, SIGMA_M), (20.0, 0.02)],  # the last one: one camera
)
def test_a_small_or_an_uncertain_miss_is_not_a_bounce(miss_mm, sigma_m):
    f, q, final = _beside_the_rest(miss_mm * 1e-3, sigma_m, stream=True)
    assert f.checks.path_misses_rest is False and PATH_MISSES_REST not in _causes(q)
    assert PATH_MISSES_REST not in [x.name for x in final.flags]
    assert q.values["ball_speed_mps"].status == "measured"


def test_trigger_mode_does_not_examine_the_place_of_the_ball_at_rest():
    f, q, final = _beside_the_rest(0.031, stream=False)
    assert f.checks.path_misses_rest is None and final.examined == FLAG_NAMES
    assert PATH_MISSES_REST not in _causes(q)
    assert q.values["ball_speed_mps"].status == "measured"


def _ok_fit(t, session, method="stereo"):
    pos = _exact_positions(t, method=method)
    pos = replace(pos, moving=tuple(replace(p, p_unit_cov=np.eye(3) * 1e-8) for p in pos.moving))
    # The synthetic calibration is exact: its scale uncertainty is 0 (known).
    f = fit(pos, session.R_unit_fixture[:, 2], scale_sigma_ratio=0.0)
    return pos, f


def test_good_stereo_values_are_measured_with_full_confidence():
    t, _, _, session = rig.truth(_shot("study", 0.7, 60.0, 12.0, 2.0))
    pos, f = _ok_fit(t, session)
    q = quality(None, pos, f, reference(f, session))
    assert q.result == "ok" and q.flags == () and q.examined == ()
    for key in ("ball_speed_mps", "vla_deg", "hla_deg"):
        v = q.values[key]
        assert v.status == "measured" and v.confidence == 1.0 and v.method == "stereo"
    for key in ("club_speed_mps", "spin_rate_rpm", "spin_axis_deg"):
        assert q.values[key].status == "none" and q.values[key].value is None


def test_one_camera_values_have_an_estimated_hla():
    t, _, _, session = rig.truth(_shot("study", 0.7, 60.0, 12.0, 2.0))
    pos, f = _ok_fit(t, session, method="radius")
    assert f.method == "radius" and f.radius_camera == "a"
    q = quality(None, pos, f, reference(f, session))
    assert q.values["hla_deg"].status == "estimated"
    assert q.values["ball_speed_mps"].method == "radius"


def test_the_nominal_orientation_and_lens_and_an_ambiguous_association_limit_the_status():
    t, _, _, session = rig.truth(_shot("study", 0.7, 60.0, 12.0, 2.0))
    pos, f = _ok_fit(t, session)
    # The nominal orientation: the VLA (level sigma 3 degrees: above sigma_m) is estimated; the
    # aim is not known, thus the HLA has the status none (section 8.5, review of task V4-T4).
    q = quality(None, pos, f, reference(f, None))
    assert q.values["ball_speed_mps"].status == "measured"
    assert q.values["vla_deg"].status == "estimated"
    assert q.values["hla_deg"].status == "none" and q.result == "partial"
    names = {(c.name, c.keys, c.best) for c in q.causes}
    assert ("no_session_calibration", ("hla_deg",), "none") in names
    assert ("no_session_calibration", ("vla_deg",), "estimated") in names
    # The nominal lens: all three.
    q = quality(None, replace(pos, nominal_lens=True), f, reference(f, session))
    assert {q.values[k].status for k in ("ball_speed_mps", "vla_deg", "hla_deg")} == {"estimated"}
    # An ambiguous association: all three.
    amb = Association((), {"a": None, "b": None}, 0, {}, (), {}, (), True, ("rival",))
    q = quality(amb, pos, f, reference(f, session))
    assert {q.values[k].status for k in ("ball_speed_mps", "vla_deg", "hla_deg")} == {"estimated"}


def test_the_status_limits_and_the_confidence_of_the_uncertainty():
    lim = LIMITS["vla_deg"]
    assert shot_value("vla_deg", 10.0, lim.measured, "stereo").status == "measured"
    v = shot_value("vla_deg", 10.0, (lim.measured + lim.estimated) / 2, "stereo")
    assert v.status == "estimated" and v.confidence == pytest.approx(0.75)
    v = shot_value("vla_deg", 10.0, lim.estimated, "stereo")
    assert v.status == "estimated" and v.confidence == pytest.approx(0.5)
    assert shot_value("vla_deg", 10.0, lim.estimated * 1.01, "stereo").status == "none"
    # The ball speed limits are relative: 0.5 % and 3 %.
    assert shot_value("ball_speed_mps", 60.0, 0.30, "stereo").status == "measured"
    assert shot_value("ball_speed_mps", 60.0, 0.31, "stereo").status == "estimated"
    assert shot_value("ball_speed_mps", 60.0, 1.81, "stereo").status == "none"
    for bad in (float("nan"), float("inf"), -1.0, None):
        assert shot_value("vla_deg", 10.0, bad, "stereo").status == "none"
    for bad in (float("nan"), float("inf"), None):
        assert shot_value("vla_deg", bad, 0.1, "stereo").status == "none"
    assert shot_value("hla_deg", -1.0, 0.1, "stereo").status == "measured"
    assert shot_value("vla_deg", 10.0, 0.1, "stereo", best="none").status == "none"


def test_a_flash_of_another_frame_is_not_counted():
    t, flashes, _, session = rig.truth(_shot("study", 0.7, 60.0, 12.0, 2.0))
    other = tuple(replace(f, frame=1) for f in flashes)
    f = fit(_exact_positions(t), session.R_unit_fixture[:, 2], flashes=other)
    assert f.checks.flashes_before_launch is None and f.checks.launch_lead_us is not None
    assert isinstance(flashes[0], Flash)
