"""The generator of the radar bench: movements, cases and sets (issue #413)."""

from __future__ import annotations

import argparse
import dataclasses
import json
import math
from pathlib import Path

import numpy as np
import pytest

from flopshot.analysis.radar import RadarGeometry, radar_speed
from flopshot.radarbench import motion as mo
from flopshot.radarbench.format import KINDS, OTHER_KINDS, SWING_KINDS, read_set
from flopshot.radarbench.gen_signal import WAVELENGTH_M, Reflector, render
from flopshot.radarbench.generate import (
    ACTIONS,
    DEFAULT_COUNTS,
    MAX_SPEED_MPS,
    RANGES,
    STYLES,
    Plan,
    add_arguments,
    generate_set,
    make_case,
    plan_case,
    plan_set,
    run,
)

FS = 48_000


def _speed(motion: mo.Motion, t: np.ndarray) -> np.ndarray:
    return np.linalg.norm(np.gradient(motion(t), t, axis=1), axis=0)


def _reflector(plan: Plan, name: str) -> Reflector:
    return next(r for r in plan.reflectors if r.name == name)


# ---------------------------------------------------------------- the same data, the format


@pytest.mark.parametrize("kind", KINDS)
def test_the_same_seed_gives_the_same_case(kind: str) -> None:
    case, samples = make_case(kind, 11)
    again, same = make_case(kind, 11)
    assert case == again and np.array_equal(samples, same)
    assert not np.array_equal(samples[:4800], make_case(kind, 12)[1][:4800])
    assert samples.dtype == np.int32 and samples.shape == (case.n, 2) and case.n % 240 == 0
    assert np.abs(samples).max() < 2**23


def test_a_set_obeys_the_format_and_is_the_same_for_the_same_seed(tmp_path: Path) -> None:
    small = dict.fromkeys(KINDS, 0) | {"swing": 1, "noise": 1, "walk": 1, "other": 1}
    generate_set(tmp_path / "a", seed=5, counts=small)
    generate_set(tmp_path / "b", seed=5, counts=small)
    files = sorted(p.relative_to(tmp_path / "a") for p in (tmp_path / "a").rglob("*.*"))
    assert len(files) == 5
    for f in files:
        assert (tmp_path / "a" / f).read_bytes() == (tmp_path / "b" / f).read_bytes()
    back = read_set(tmp_path / "a")
    assert [c.kind for c in back.cases] == ["swing", "noise", "walk", "other"]
    assert "not a measurement" in back.generator["note"] and back.generator["seed"] == 5
    for case in back.cases:
        samples = back.samples(case)
        assert samples.shape == (case.n, 2)
        # The parameters of the case make it again.
        given = {k: case.params[k] for k in case.params["given"]}
        assert np.array_equal(make_case(case.kind, case.params["seed"], **given)[1], samples)
    json.dumps([dict(c.params) for c in back.cases], allow_nan=False)


def test_the_standard_set_has_the_counts_and_the_speeds() -> None:
    plans = plan_set(1)
    assert len(plans) == sum(DEFAULT_COUNTS.values())
    assert DEFAULT_COUNTS["swing"] >= 60 and all(DEFAULT_COUNTS[k] >= 20 for k in OTHER_KINDS)
    speeds = sorted(p.params["club_speed_mps"] for _, p in plans if p.kind == "swing")
    assert speeds[0] < 6.0 and speeds[-1] > 54.0 and np.diff(speeds).max() < 2.0
    assert {p.params["style"] for _, p in plans if p.kind == "walk"} == set(STYLES)
    assert {p.params["action"] for _, p in plans if p.kind == "other"} == set(ACTIONS)
    for _, plan in plans:
        for name, value in plan.params.items():
            r = RANGES.get(f"{plan.kind}.{name}") or RANGES.get(name)
            if r is not None:
                assert r.low <= value <= r.high, (plan.kind, name)


def test_a_given_value_changes_only_that_value() -> None:
    free, given = plan_case("swing", 3).params, plan_case("swing", 3, radar_side_m=0.7).params
    assert given["radar_side_m"] == 0.7 and given["given"] == ["radar_side_m"]
    changed = {k for k in free if free[k] != given[k]}
    assert changed == {"given", "radar_side_m", "club_snr_db"}


@pytest.mark.parametrize(
    ("kind", "given"),
    [
        ("jump", {}),
        ("walk", {"club_speed_mps": 30.0}),
        ("walk", {"style": "run"}),
        ("swing", {"noise_only_s": 1.0}),
        ("swing", {"club_speed_mps": math.nan}),
        ("swing", {"club_speed_mps": 0.0}),
    ],
)
def test_a_bad_value_is_refused(kind: str, given: dict) -> None:
    with pytest.raises(ValueError):
        plan_case(kind, 1, **given)


# ---------------------------------------------------------------- the noise at the start


@pytest.mark.parametrize("kind", [k for k in KINDS if k != "noise"])
def test_a_case_starts_with_2_s_of_noise_only(kind: str) -> None:
    case, samples = make_case(kind, 21, hum_counts=0.0)
    assert case.motion_from_us is not None and case.motion_from_us >= 2e6
    quiet = samples[: int(case.motion_from_us * 1e-6 * FS)].astype(float)
    sigma = case.params["noise_sigma"]
    assert quiet.std(axis=0) == pytest.approx([sigma, sigma], rel=0.02)
    assert quiet.mean(axis=0) == pytest.approx([case.params["dc_q"], case.params["dc_i"]], abs=30)
    # Each part of it is equal: no signal before the first movement.
    parts = quiet[: quiet.shape[0] // 4800 * 4800].reshape(-1, 4800, 2).std(axis=1)
    assert parts == pytest.approx(np.full(parts.shape, sigma), rel=0.06)


@pytest.mark.parametrize("kind", [k for k in KINDS if k != "noise"])
def test_nothing_moves_before_the_first_movement(kind: str) -> None:
    for seed in range(6):
        plan = plan_case(kind, seed)
        t = np.linspace(0.0, plan.motion_from_s, 50)
        soon = np.linspace(plan.motion_from_s, plan.motion_from_s + 0.4, 50)
        for r in plan.reflectors:
            assert np.ptp(r.motion(t), axis=1).max() == 0.0, r.name
        assert max(np.ptp(r.motion(soon), axis=1).max() for r in plan.reflectors) > 1e-4


def test_the_noise_kind_has_no_movement_and_has_the_hum() -> None:
    case, samples = make_case("noise", 2, hum_counts=4000.0, hum_hz=60, noise_sigma=500.0)
    assert case.motion_from_us is None and case.impact_us is None
    spec = np.abs(np.fft.rfft((samples[:, 0] - samples[:, 0].mean()) * np.hanning(case.n)))
    assert np.fft.rfftfreq(case.n, 1 / FS)[spec.argmax()] == pytest.approx(60.0, abs=0.5)


# ---------------------------------------------------------------- the swings


@pytest.mark.parametrize("kind", SWING_KINDS)
@pytest.mark.parametrize("speed", [5.0, 15.0, 35.0, 55.0])
def test_the_club_head_is_at_the_ball_at_the_impact(kind: str, speed: float) -> None:
    for seed in range(4):
        plan = plan_case(kind, seed, club_speed_mps=speed)
        head, impact = _reflector(plan, "club_head"), plan.impact_s
        ball = np.array([0.0, 0.0, plan.params["ball_z_m"]])
        at = head.motion(np.array([impact]))[:, 0]
        # The back of the ball: one ball radius from its centre.
        assert np.linalg.norm(at - ball) == pytest.approx(0.021335, abs=1e-6)
        assert at[0] < 0.0
        dt = 1e-6
        p = head.motion(np.array([impact - dt, impact]))
        assert np.linalg.norm(p[:, 1] - p[:, 0]) / dt == pytest.approx(speed, rel=1e-3)
        # The downswing starts at the top: the head is at rest there, and is the fastest at the
        # impact. The backswing is slower than the downswing.
        assert plan.motion_from_s < plan.swing_from_s < impact
        t = np.arange(plan.motion_from_s, impact, 1e-4)
        v = _speed(head.motion, t)
        assert v[np.abs(t - plan.swing_from_s).argmin()] < 0.1 * speed
        assert v.max() < 1.005 * speed and v[t < plan.swing_from_s].max() < 16.0
        # The other parts of the player are slower than the club head at the impact.
        t = np.array([impact - 2 * dt, impact - dt])
        for r in plan.reflectors:
            if r.name not in ("club_head", "ball"):
                q = r.motion(t)
                assert np.linalg.norm(q[:, 1] - q[:, 0]) / dt < 0.92 * speed, r.name


def test_the_club_goes_away_in_the_backswing_and_comes_nearer_in_the_downswing() -> None:
    plan = plan_case("swing", 8, club_speed_mps=40.0, radar_side_m=0.6)
    head = _reflector(plan, "club_head").motion
    radar = np.asarray(plan.radar.position)[:, None]

    def distance(t: float) -> float:
        return float(np.linalg.norm(head(np.array([t])) - radar))

    back = plan.motion_from_s
    assert distance(back + 0.35) > distance(back) + 0.05
    assert distance(plan.impact_s - 0.02) > distance(plan.impact_s) + 0.2


def test_the_frequency_before_the_impact_is_the_doppler_frequency_of_the_head() -> None:
    plan = plan_case("swing", 8, club_speed_mps=40.0, radar_side_m=0.6)
    quiet = dataclasses.replace(plan.channel, noise_sigma=0.0, iq_gain_db=0.0, iq_phase_deg=0.0)
    head = _reflector(plan, "club_head")
    s = render([head], plan.radar, quiet, plan.n, motion_from_s=plan.motion_from_s)
    mid = plan.impact_s - 0.010
    k = round(mid * FS) - 48
    z = s[k : k + 96, 0] + 1j * s[k : k + 96, 1]
    spec = np.abs(np.fft.fft((z - s.mean(axis=0) @ [1, 1j]) * np.hanning(96), 8192))
    peak = np.fft.fftfreq(8192, 1 / FS)[spec.argmax()]
    p = head.motion(np.array([mid - 1e-5, mid + 1e-5])) - np.asarray(plan.radar.position)[:, None]
    r = np.linalg.norm(p, axis=0)
    expected = 2.0 * (r[0] - r[1]) / 2e-5 / WAVELENGTH_M
    assert expected > 3000.0 and peak == pytest.approx(expected, abs=60.0)


def test_the_ball_is_only_in_the_swings_with_a_ball() -> None:
    for kind in SWING_KINDS:
        plan = plan_case(kind, 4, club_speed_mps=45.0)
        balls = [r for r in plan.reflectors if r.name == "ball"]
        assert len(balls) == (kind != "practice_swing")
        for ball in balls:
            t = np.array([0.0, plan.impact_s, plan.impact_s + 0.001, plan.impact_s + 0.0011])
            p = ball.motion(t)
            assert np.array_equal(p[:, 0], p[:, 1])
            speed = np.linalg.norm(p[:, 3] - p[:, 2]) / 1e-4
            assert speed == pytest.approx(plan.params["ball_speed_mps"], rel=0.01)
            net = ball.motion(np.array([ball.until_s]))[:, 0]
            assert np.hypot(*net[:2]) == pytest.approx(plan.params["net_m"], rel=0.2)


def test_the_waggles_come_before_the_swing() -> None:
    plan = plan_case("address_then_swing", 6)
    head = _reflector(plan, "club_head").motion
    back = plan.swing_from_s - plan.params["top_s"] - plan.params["backswing_s"]
    t = np.arange(plan.motion_from_s, back, 1e-3)
    assert _speed(head, t).max() == pytest.approx(plan.params["waggle_mps"], rel=0.12)
    rest = np.linspace(back - plan.params["wait_s"], back, 20)
    assert np.ptp(head(rest), axis=1).max() < 1e-6


def _club_track(plan: Plan, samples: np.ndarray):
    a = int((plan.impact_s - 0.06) * FS)
    window = samples[a : a + 7200]
    ball = _reflector(plan, "club_head").motion(np.array([plan.impact_s]))[:, 0]
    geometry = RadarGeometry(*(float(v) for v in ball - np.array(plan.radar.position)))
    return radar_speed(window, FS, a * 1e6 / FS, [], plan.impact_s * 1e6, geometry, approach_sign=1)


def test_the_analysis_finds_the_club_speed() -> None:
    # The analysis (vision-design.md 8.10) fits an arc with a constant speed to the last 30 ms. The
    # club head of the generator becomes faster until the impact. Thus the result is near the mean
    # speed of the last 20 ms, and less than the speed at the impact. At 50 m/s the club is more
    # than 1 m away at the start of these 30 ms, and the trace is too weak: no speed.
    for seed, speed, side in ((1, 28.0, 0.5), (2, 35.0, 0.6), (3, 42.0, 0.7)):
        plan = plan_case("swing", seed, club_speed_mps=speed, radar_side_m=side)
        head = _reflector(plan, "club_head")
        t = np.linspace(plan.impact_s - 0.020, plan.impact_s, 2001)
        mean = float(_speed(head.motion, t).mean())
        found = _club_track(plan, plan.samples()).speed_mps
        assert found is not None
        assert found == pytest.approx(mean, rel=0.08)
        assert -0.13 < found / speed - 1.0 < 0.0

        # The same path of the club head with a constant speed: the model of the analysis.
        grid = np.linspace(plan.impact_s - 0.2, plan.impact_s + 0.05, 5001)
        path = head.motion(grid)
        way = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(path, axis=1), axis=0))])
        at_impact = np.interp(plan.impact_s, grid, way)

        def constant(t, grid=grid, path=path, way=way, at=at_impact, v=speed, t0=plan.impact_s):
            s = np.clip(at + v * (t - t0), 0.0, way[-1])
            return np.stack([np.interp(s, way, p) for p in path])

        only = dataclasses.replace(
            plan, reflectors=(Reflector("club_head", constant, head.amplitude),), fade_db=0.0
        )
        found = _club_track(plan, only.samples()).speed_mps
        assert found == pytest.approx(speed, rel=0.07)


# ---------------------------------------------------------------- the movements that are no swing


@pytest.mark.parametrize("kind", OTHER_KINDS)
def test_no_reflector_is_faster_than_the_limit_of_the_kind(kind: str) -> None:
    fastest = 0.0
    for seed in range(40):
        plan = plan_case(kind, seed)
        assert plan.impact_s is None and plan.swing_from_s is None
        t = np.arange(0.0, plan.n / FS, 1e-3)
        fastest = max([fastest, *(_speed(r.motion, t).max() for r in plan.reflectors)])
    assert fastest <= MAX_SPEED_MPS[kind]
    assert fastest >= 0.7 * MAX_SPEED_MPS[kind]  # the limit is not far from the data


@pytest.mark.parametrize("kind", [k for k in OTHER_KINDS if k != "noise"])
def test_the_limit_is_kept_at_the_largest_speeds(kind: str) -> None:
    names = [k for k in RANGES if k.endswith("_mps") and k not in ("club_speed_mps",)]
    for seed in range(12):
        used = plan_case(kind, seed).params
        given = {k: RANGES[k].high for k in names if k in used}
        assert given
        plan = plan_case(kind, seed, **given)
        t = np.arange(0.0, plan.n / FS, 1e-3)
        for r in plan.reflectors:
            assert _speed(r.motion, t).max() <= MAX_SPEED_MPS[kind], r.name


@pytest.mark.parametrize("style", STYLES)
def test_a_walk_has_the_smallest_distance_and_the_speed(style: str) -> None:
    plan = plan_case("walk", 9, style=style)
    t = np.arange(0.0, plan.n / FS, 1e-3)
    p = _reflector(plan, "chest").motion(t)
    d = np.hypot(*(p[:2] - np.asarray(plan.radar.position)[:2, None]))
    assert d.min() == pytest.approx(plan.params["walk_near_m"], abs=0.01)
    v = _speed(_reflector(plan, "chest").motion, t)
    assert v.max() == pytest.approx(plan.params["walk_mps"], rel=0.01)
    foot = _speed(_reflector(plan, "foot_left").motion, t)
    assert 2.2 * v.max() < foot.max() < 2.8 * v.max()


def test_the_hand_puts_the_ball_down() -> None:
    plan = plan_case("ball_place", 3)
    t = np.arange(0.0, plan.n / FS, 1e-3)
    ball = _reflector(plan, "ball").motion(t)[:, -1]
    assert ball == pytest.approx([0.0, 0.0, plan.params["ball_z_m"]], abs=1e-9)
    hand = _reflector(plan, "hand").motion(t)
    assert np.linalg.norm(hand - ball[:, None], axis=0).min() == pytest.approx(0.05, abs=1e-6)
    assert hand[:, -1] == pytest.approx(hand[:, 0], abs=1e-9)


# ---------------------------------------------------------------- the command line


def _args(*text: str) -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    add_arguments(parser)
    return parser.parse_args(list(text))


def test_the_command_writes_a_set_and_refuses_a_used_folder(tmp_path: Path, capsys) -> None:
    args = _args(str(tmp_path / "s"), "--seed", "3", "--only", "--count", "walk=2")
    assert run(args) == 0
    assert "2 cases" in capsys.readouterr().out
    assert [c.name for c in read_set(tmp_path / "s").cases] == ["walk_000", "walk_001"]
    assert run(args) == 2
    assert "not empty" in capsys.readouterr().err
    assert run(_args(str(tmp_path / "t"), "--only")) == 2
    assert "--only needs --count" in capsys.readouterr().err
    assert not (tmp_path / "t").exists()
    with pytest.raises(SystemExit):
        _args(str(tmp_path), "--count", "jump=2")
