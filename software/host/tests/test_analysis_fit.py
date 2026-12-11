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
import subprocess
import sys
from dataclasses import replace

import associate_rig as rig
import numpy as np
import pytest
from test_analysis_position import _association

from flopshot.analysis.fit import NOMINAL_R_UNIT_FIXTURE, fit
from flopshot.analysis.position import position
from flopshot.analysis.quality import LIMITS, quality, shot_value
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
    for p in ("default", "study")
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


def test_a_slow_chip_needs_gravity_in_the_model():
    t, _, _, session = rig.truth(_shot("study", 0.5, 5.0, 45.0, 0.0))
    pos = _exact_positions(t)
    with_g = reference(fit(pos, session.R_unit_fixture[:, 2]), session)
    without = fit(pos, None)
    assert not without.gravity
    no_g = reference(without, session)
    e_with = abs(with_g.vla_deg - 45.0)
    e_without = abs(no_g.vla_deg - 45.0)
    print(f"\nslow chip 5 m/s 45 deg: VLA error {e_with:.2e} deg with gravity, {e_without:.3f}")
    assert e_with < 1e-6
    assert e_without > 0.2  # gravity changes the slope in the 9 ms of the study pattern


@pytest.mark.parametrize("profile", ["default", "study"])
def test_air_drag_gives_a_small_known_bias(profile):
    """Air drag is not in the model (section 8.4 step 7). With the drag of assumption A10 the
    speed comes out a little low; the bias is far inside the limit of 1 %."""
    t, session = _truth_drag(_shot(profile, 0.7, 80.0, 10.0, 0.0))
    f = fit(_exact_positions(t), session.R_unit_fixture[:, 2])
    a = reference(f, session)
    e_speed, e_vla, e_hla, e_launch = _errors(f, a, t)
    print(f"\n{profile} drag at 80 m/s: speed {e_speed:+.3f} %, VLA {e_vla:+.4f} deg")
    assert -0.3 < e_speed < 0.0
    assert abs(e_vla) < 0.05 and abs(e_hla) < 0.01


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
    # The nominal orientation adds 3 degrees of aim and level uncertainty (section 8.5).
    assert a.vla_sigma_deg == pytest.approx(math.hypot(a.vla_fit_sigma_deg, 3.0))
    tilt = 3.0 * math.tan(math.radians(a.vla_deg))
    assert a.hla_sigma_deg == pytest.approx(math.sqrt(a.hla_fit_sigma_deg**2 + 9.0 + tilt**2))


# ---------------------------------------------------------------- Monte Carlo

MC_CASES = [(p, d) for p in ("default", "study") for d in (0.5, 0.7)]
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
        s = (
            100.0 * f.ball_speed_sigma_mps / t.shot.ball_speed_mps,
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
    # The milestone limits for speed and VLA (1 %, 0.5 degrees) hold in all four cells; the
    # HLA of the default profile does not (section 9.4: 2 images after the impact, 0.10 m).
    assert p95[0] < 1.0 and p95[1] < 0.5
    if profile == "study":
        assert p95[2] < 0.5


# ---------------------------------------------------------------- special cases


def test_without_a_ball_at_rest_the_fit_gives_values_and_no_launch_time():
    t, flashes, _, session = rig.truth(_shot("study", 0.5, 60.0, 12.0, 2.0))
    pos = _exact_positions(t, rest=False)
    f = fit(pos, session.R_unit_fixture[:, 2], flashes=flashes)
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
    from flopshot.analysis.types import RadarValues

    radar = RadarValues(ball_speed_mps=59.0, ball_speed_sigma_mps=0.5)
    f = fit(pos, session.R_unit_fixture[:, 2], flashes=flashes, mic_impact_us=impact, radar=radar)
    assert f.checks.mic_launch_difference_us == pytest.approx(-20.0, abs=1e-3)
    assert f.checks.radar_ball_difference == pytest.approx(1.0 / 59.0, rel=1e-6)
    assert f.checks.radar_ball_z > 0.0


# ---------------------------------------------------------------- the value status


def _ok_fit(t, session, method="stereo"):
    pos = _exact_positions(t, method=method)
    pos = replace(pos, moving=tuple(replace(p, p_unit_cov=np.eye(3) * 1e-8) for p in pos.moving))
    f = fit(pos, session.R_unit_fixture[:, 2])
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
    # The nominal orientation: the VLA and the HLA (sigma 3 degrees: above sigma_m).
    q = quality(None, pos, f, reference(f, None))
    assert q.values["ball_speed_mps"].status == "measured"
    assert q.values["vla_deg"].status == "estimated"
    assert q.values["hla_deg"].status == "estimated" and q.result == "partial"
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


def test_the_new_modules_do_not_import_qt():
    code = (
        "import sys\n"
        "import flopshot.analysis.fit, flopshot.analysis.reference, flopshot.analysis.quality\n"
        "import flopshot.analysis.pipeline\n"
        "assert not any(m.startswith(('PySide6', 'PyQt')) for m in sys.modules)\n"
    )
    subprocess.run([sys.executable, "-c", code], check=True)
