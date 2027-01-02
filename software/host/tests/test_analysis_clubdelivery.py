"""Tests of the attack angle of the club, its height at the impact and the contact class
(vision-design.md section 8.6.3, issue #689): ``flopshot.analysis.clubdelivery``.

The club of these tests moves on a vertical circle with a constant speed. Its velocity at the impact
is known exactly."""

from __future__ import annotations

import math
from dataclasses import replace
from typing import Any

import numpy as np
import pytest
import test_analysis_club as rig

from flopshot.analysis.clubdelivery import ClubDelivery, club_delivery
from flopshot.analysis.lenses import NOMINAL_R_UNIT_FIXTURE
from flopshot.analysis.result import club_delivery as club_json
from flopshot.analysis.result import to_json
from flopshot.analysis.settings import AnalysisSettings
from flopshot.analysis.types import SHOT_KEYS, ClubPosition, ClubResult
from flopshot.storage.results import check_analysis_object

SETTINGS = AnalysisSettings()
IMPACT_US = 5_000_000.0
SPEED, RADIUS = 30.0, 1.5
#: The times of the club points before the impact (ms).
THREE = (9.0, 5.5, 2.0)


def arc(ms: float, attack_deg: float, height_mm: float, along_mm: float = -25.0) -> np.ndarray:
    """The club ``ms`` before the impact, from the centre of the ball (target frame, m)."""
    end = math.radians(attack_deg)
    now = end - SPEED / RADIUS * ms * 1e-3
    x = RADIUS * (math.sin(now) - math.sin(end))
    z = -RADIUS * (math.cos(now) - math.cos(end))
    return np.array([x + along_mm * 1e-3, 0.0, z + height_mm * 1e-3])


def track(
    times_ms: tuple[float, ...] = THREE,
    *,
    attack: float = -4.0,
    height: float = 9.0,
    along: float = -25.0,
    sigma_m: float = 2e-4,
    r: np.ndarray = NOMINAL_R_UNIT_FIXTURE,
    **changes: Any,
) -> ClubResult:
    """The result of the club step for the points of the arc."""
    points = [rig.REST + r @ arc(ms, attack, height, along) for ms in times_ms]
    positions = tuple(
        ClubPosition(k, IMPACT_US - 1e3 * ms, {}, p, np.eye(3) * sigma_m**2, "stereo")
        for k, (ms, p) in enumerate(zip(times_ms, points, strict=True))
    )
    v = (points[-1] - points[-2]) / ((times_ms[-2] - times_ms[-1]) * 1e-3)
    result = ClubResult(
        club_speed_mps=float(np.linalg.norm(v)),
        club_speed_sigma_mps=0.5,
        method="stereo",
        impact_us=IMPACT_US,
        impact_sigma_us=25.0,
        v_unit_mps=v,
        positions=positions,
        velocity_points=2,
    )
    return replace(result, **changes)


def deliver(club: ClubResult | None, session: Any = rig.SESSION, **settings: Any) -> ClubDelivery:
    return club_delivery(club, rig._at_rest(), session, replace(SETTINGS, **settings))


@pytest.mark.parametrize("times", [THREE, (12.5, 9.0, 5.5, 2.0)])
@pytest.mark.parametrize("attack", [-6.0, 0.0, 3.0])
def test_the_curve_gives_the_angle_at_the_impact(times: tuple[float, ...], attack: float) -> None:
    d = deliver(track(times, attack=attack))
    assert d.attack_angle.method == "curve" and d.points == len(times)
    assert d.attack_angle.value == pytest.approx(attack, abs=0.12)
    assert d.height_at_impact.value == pytest.approx(9.0, abs=0.5)
    assert d.contact == "solid" and d.reason is None


def test_two_points_give_the_last_interval_with_a_larger_uncertainty() -> None:
    d = deliver(track(THREE[1:]))
    angle = d.attack_angle
    assert (angle.method, angle.status, d.points) == ("last_interval", "estimated", 2)
    # The mean of the interval is the angle 3.75 ms before the impact: too much down.
    assert angle.value == pytest.approx(-4.0 - math.degrees(SPEED / RADIUS * 3.75e-3), abs=0.05)
    assert angle.uncertainty is not None and angle.uncertainty > 3.0
    less = deliver(track(THREE[1:]), club_attack_curve_sigma_deg=1.0).attack_angle
    assert less.uncertainty == pytest.approx(math.sqrt(angle.uncertainty**2 - 3.0**2 + 1.0))
    # The height follows the same line, and its uncertainty contains the curve.
    height = d.height_at_impact
    assert height.method == "last_interval" and height.status == "estimated"
    assert height.value is not None and height.uncertainty is not None
    assert abs(height.value - 9.0) < 2.0 * height.uncertainty


def test_without_an_impact_time_there_is_an_angle_but_no_height() -> None:
    d = deliver(track(impact_us=None, impact_sigma_us=None))
    assert d.attack_angle.method == "last_interval" and d.attack_angle.status == "estimated"
    assert d.height_at_impact.status == "none" and d.contact is None
    assert d.reason == "no_impact_time"


def test_the_last_interval_is_the_velocity_of_the_club_step() -> None:
    """Also if the club step used the line of the last 3 points."""
    club = track((12.5, *THREE), impact_us=None)
    t = np.array([p.t_us for p in club.positions[-3:]]) * 1e-6
    p = np.array([p.p_unit_m for p in club.positions[-3:]])
    for used, v in ((2, club.v_unit_mps), (3, np.polyfit(t - t.mean(), p, 1)[0])):
        assert v is not None
        vx, vy, vz = NOMINAL_R_UNIT_FIXTURE.T @ v
        angle = deliver(replace(club, velocity_points=used)).attack_angle.value
        assert angle == pytest.approx(math.degrees(math.atan2(vz, math.hypot(vx, vy))), abs=1e-6)


@pytest.mark.parametrize(
    ("gap_ms", "along", "reason"),
    [
        (8.9, -25.0, None),
        (9.1, -25.0, "impact_too_late"),
        (2.0, -59.0, None),
        (2.0, -62.0, "not_at_ball"),
        (2.0, 9.0, None),
        (2.0, 11.0, "not_at_ball"),
    ],
)
def test_the_rules_of_the_height(gap_ms: float, along: float, reason: str | None) -> None:
    club = track((gap_ms + 7.0, gap_ms + 3.5, gap_ms), along=along)
    d = deliver(club)
    assert d.reason == reason and d.attack_angle.status != "none"
    assert (d.height_at_impact.status == "none") == (reason is not None) == (d.contact is None)
    wide = {"club_impact_gap_max_ms": 10.0, "club_impact_behind_max_mm": 70.0}
    assert deliver(club, **wide, club_impact_ahead_max_mm=20.0).reason is None


def test_the_limit_of_a_topped_shot() -> None:
    assert deliver(track(height=24.0)).contact == "solid"
    assert deliver(track(height=26.0)).contact == "topped"
    assert deliver(track(height=26.0), club_topped_height_mm=30.0).contact == "solid"
    assert deliver(track(height=26.0)).height_at_impact.status == "estimated"


def test_the_orientation_is_that_of_the_launch_angles() -> None:
    """The session calibration if it applies, else the given nominal orientation."""
    tilt = math.radians(10.0)
    turn = np.array(
        [[math.cos(tilt), 0, math.sin(tilt)], [0, 1, 0], [-math.sin(tilt), 0, math.cos(tilt)]]
    )
    r = NOMINAL_R_UNIT_FIXTURE @ turn
    club = track(r=r)
    with_session = deliver(club, replace(rig.SESSION, R_unit_fixture=r))
    assert with_session.attack_angle.value == pytest.approx(-4.0, abs=0.12)
    for session in (None, replace(rig.SESSION, status="fail")):
        plain = club_delivery(club, rig._at_rest(), session, SETTINGS)
        given = club_delivery(club, rig._at_rest(), session, SETTINGS, nominal=r)
        assert abs(plain.attack_angle.value - given.attack_angle.value) == pytest.approx(10.0)
        assert given.attack_angle.value == pytest.approx(-4.0, abs=0.12)
        # The level of the nominal orientation is known to 3 degrees.
        assert given.attack_angle.status == "estimated"
        assert given.attack_angle.uncertainty > SETTINGS.nominal_level_sigma_deg
    d = deliver(club, None, nominal_level_sigma_deg=None)
    assert d.reason == "level_not_known" and d.attack_angle.status == "none"


def test_an_uncertain_curve_gives_the_last_interval() -> None:
    """A curve through points that are not exact can be worse than the mean of the interval."""
    d = deliver(track(sigma_m=2.2e-3))
    assert d.attack_angle.method == d.height_at_impact.method == "last_interval"
    d = deliver(track(sigma_m=2e-2))
    assert d.attack_angle.status == d.height_at_impact.status == "none"
    assert d.reason == "not_certain" and d.contact is None


@pytest.mark.parametrize("times", [THREE, THREE[1:]])
def test_the_uncertainty_agrees_with_a_monte_carlo(times: tuple[float, ...]) -> None:
    sigma = 5e-4
    settings = {"club_attack_curve_sigma_deg": 0.0}
    session = replace(rig.SESSION, level_sigma_deg=0.0)
    club = track(times, sigma_m=sigma, impact_sigma_us=0.0)
    rng = np.random.default_rng(689)
    angles, heights = [], []
    for _ in range(1500):
        moved = tuple(
            replace(p, p_unit_m=p.p_unit_m + rng.normal(0.0, sigma, 3)) for p in club.positions
        )
        d = deliver(replace(club, positions=moved), session, **settings)
        angles.append(d.attack_angle.value)
        heights.append(d.height_at_impact.value)
    d = deliver(club, session, **settings)
    assert np.std(angles) == pytest.approx(d.attack_angle.uncertainty, rel=0.08)
    assert np.std(heights) == pytest.approx(d.height_at_impact.uncertainty, rel=0.08)


def test_without_a_club_track_the_reason_is_that_of_the_club_step() -> None:
    assert deliver(None) == ClubDelivery(reason="no_club_track")
    assert deliver(ClubResult(reason="few_club_images")) == ClubDelivery(reason="few_club_images")
    bad = track()
    nan = replace(bad.positions[0], p_unit_m=np.full(3, np.nan))
    assert deliver(replace(bad, positions=(nan, *bad.positions[1:]))).reason == "non_finite"


@pytest.mark.parametrize("method", ["stereo", "ball_depth"])
def test_the_two_methods_of_the_club_step(method: str) -> None:
    """The club of ``test_analysis_club`` moves on a straight line that goes up."""
    cams = ["a", "b"] if method == "stereo" else ["a"]
    club = rig._run(rig._association({c: list(range(8)) for c in cams}), session=rig.SESSION)
    assert club.method == method and club.positions_cov is not None
    for i, p in enumerate(club.positions):
        block = club.positions_cov[3 * i : 3 * i + 3, 3 * i : 3 * i + 3]
        assert np.allclose(block, p.p_unit_cov, rtol=1e-3, atol=1e-12)
    between = club.positions_cov[:3, 3:6]
    # The two cameras: independent points. One camera: the same error of the depth.
    assert np.allclose(between, 0.0) == (method == "stereo")
    d = deliver(club)
    vx, vy, vz = NOMINAL_R_UNIT_FIXTURE.T @ rig.DIRECTION
    true = math.degrees(math.atan2(vz, math.hypot(vx, vy)))
    assert d.attack_angle.value == pytest.approx(true, abs=0.6)
    assert d.attack_angle.status == "estimated"


def test_the_object_club_and_the_shot_without_a_change() -> None:
    assoc = rig._association()
    res = rig._run(assoc, session=rig.SESSION)
    q = rig._quality(res)
    before = rig._json(res, q, assoc)
    assert "club" not in before and check_analysis_object(before) == []

    def object_with(delivery: ClubDelivery) -> dict[str, Any]:
        with pytest.MonkeyPatch.context() as patch:
            given = lambda result, *a, **kw: to_json(  # noqa: E731
                replace(result, club_delivery=delivery), *a, **kw
            )
            patch.setattr(rig, "to_json", given)
            return rig._json(res, q, assoc)

    d = deliver(track())
    obj = object_with(d)
    assert check_analysis_object(obj) == []
    assert {k: v for k, v in obj.items() if k != "club"} == before
    assert tuple(obj["shot"]) == SHOT_KEYS
    club = obj["club"]
    assert list(club) == ["attack_angle_deg", "height_at_impact_mm", "contact", "points", "reason"]
    assert club["attack_angle_deg"]["value"] == d.attack_angle.value
    assert club["attack_angle_deg"]["method"] == "curve"
    assert (club["contact"], club["points"], club["reason"]) == ("solid", 3, None)
    empty = object_with(ClubDelivery(reason="few_club_images"))
    assert check_analysis_object(empty) == []
    assert empty["club"]["contact"] is None and empty["club"]["reason"] == "few_club_images"


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("contact", "thin"),
        ("points", -1),
        ("points", 1.5),
        ("reason", 3),
        ("attack_angle_deg", None),
        ("height_at_impact_mm", {"value": 1.0, "status": "none"}),
    ],
)
def test_the_check_finds_a_bad_club_object(key: str, value: Any) -> None:
    assoc = rig._association()
    res = rig._run(assoc)
    obj = rig._json(res, rig._quality(res), assoc)
    obj["club"] = club_json(deliver(track()))
    assert check_analysis_object(obj) == []
    obj["club"][key] = value
    assert any(p.startswith(f"club.{key}") for p in check_analysis_object(obj))
    obj["club"] = {**club_json(ClubDelivery()), "contact": "solid"}
    assert any("club.contact" in p for p in check_analysis_object(obj))


def test_club_json_without_a_delivery() -> None:
    assert club_json(None) is None
