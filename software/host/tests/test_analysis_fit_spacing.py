"""Tests of the other flash spacings of a fit of 2 positions (vision-design.md section 8.4,
issue #415).

Two positions have no residual, and the time between them comes only from their flash numbers.
The fit examines each other pair of flashes of the frame (``FitChecks.spacing_alternatives``).
The tests make the positions directly: a ball with a constant velocity along the target line
(no level, thus no gravity), 8 flashes with 1750 us between them.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import numpy as np
import pytest

from flopshot.analysis.fit import fit
from flopshot.analysis.settings import AnalysisSettings
from flopshot.analysis.types import (
    Association,
    BallAtRest,
    BallFit,
    BallImage,
    BallObservation,
    BallPosition,
    BallPositions,
    FitChecks,
    Flash,
    RadarValues,
)

PERIOD_US = 1750.0
START_US = 500_000.0
WIDTH_US = 20
SPEED_MPS = 34.4  # the ball speed of the reproduction of issue #415
LEAD_M = 0.009  # the path from the ball at rest to the first image
SIGMA_M = 1e-4
REST_M = np.array([0.0, 0.0, 0.7])
#: The direction of the ball: along the target line, 12 degrees up (unit frame: Y is down).
DIRECTION = np.array([np.cos(np.radians(12.0)), -np.sin(np.radians(12.0)), 0.0])


def _flashes(n: int = 8, *, times=None, frame: int = 0) -> tuple[Flash, ...]:
    times = [START_US + k * PERIOD_US for k in range(n)] if times is None else times
    return tuple(
        Flash(frame, k, round(t - WIDTH_US / 2), float(t), WIDTH_US) for k, t in enumerate(times)
    )


def _shot(
    true: tuple[int, ...],
    given: tuple[int, ...],
    *,
    speed: float = SPEED_MPS,
    lead_m: float = LEAD_M,
    flashes: tuple[Flash, ...] | None = None,
    rest: bool = True,
) -> tuple[BallPositions, float]:
    """(positions, true launch time): the ball is seen at the flashes ``true``, and the
    positions get the numbers and the times of the flashes ``given``."""
    flashes = flashes or _flashes()
    launch_us = flashes[true[0]].t_us - lead_m / speed * 1e6
    moving = tuple(
        BallPosition(
            flash=n,
            t_us=flashes[n].t_us,
            p_unit_m=REST_M + DIRECTION * speed * (flashes[k].t_us - launch_us) * 1e-6,
            p_unit_cov=np.eye(3) * SIGMA_M**2,
            method="stereo",
            reprojection_px=0.0,
            frame=flashes[n].frame,
        )
        for k, n in zip(true, given, strict=True)
    )
    at_rest = BallAtRest(
        p_unit_m=REST_M,
        p_unit_cov=np.eye(3) * SIGMA_M**2,
        p_fixture_m=None,
        status="measured",
        method="stereo",
        circles={"a": None, "b": None},
        flashes_at_rest=None,
    )
    return BallPositions(moving, at_rest if rest else None, "stereo", None), launch_us


def _spacing(f: BallFit) -> tuple:
    c = f.checks
    return (
        c.spacing_alternatives,
        c.spacing_speed_min_mps,
        c.spacing_speed_max_mps,
        c.spacing_evidence,
        c.spacing_ambiguous,
    )


def _assert_not_examined(f: BallFit) -> None:
    assert _spacing(f) == (None, None, None, (), None)


#: The reproduction: the true flashes 2 and 7 get the numbers 5 and 7, and the count of the
#: flashes at rest (5) comes from these numbers.
REPRODUCTION = {"rest_count_range": (5, 5), "rest_count_independent": False}


def test_the_reproduction_is_ambiguous_and_the_range_holds_the_true_speed():
    pos, _ = _shot((2, 7), (5, 7))
    f = fit(pos, flashes=_flashes(), **REPRODUCTION)
    # The fit agrees with the wrong flash numbers: the checks of the selected fit see nothing.
    assert f.ok and f.ball_speed_mps == pytest.approx(SPEED_MPS * 5 / 2)
    assert f.checks.launch_outside_window is False
    n, low, high, evidence, ambiguous = _spacing(f)
    # The spacings of 3 to 6 periods from the flash 1 or later: 4 + 3 + 2 + 1 pairs. One period
    # gives 172 m/s. A pair from the flash 0 has its launch before the first flash (rule 2b).
    assert n == 10 and ambiguous is True and evidence == ()
    assert low == pytest.approx(SPEED_MPS * 5 / 6)
    assert high == pytest.approx(SPEED_MPS * 5 / 2)
    assert low < SPEED_MPS < high


def test_the_last_two_flashes_with_an_independent_count_are_not_ambiguous():
    pos, _ = _shot((6, 7), (6, 7))
    f = fit(pos, flashes=_flashes(), rest_count_range=(6, 6))
    n, low, high, evidence, ambiguous = _spacing(f)
    assert n == 0 and ambiguous is False and evidence == ("rest_count",)
    assert low == high == f.ball_speed_mps == pytest.approx(SPEED_MPS)


def test_a_radar_speed_near_the_truth_keeps_the_true_spacing_only():
    """The radar contradicts the fit (the flag of before), and only the pairs with the true
    interval agree with it: the spacing stays ambiguous."""
    pos, _ = _shot((2, 7), (5, 7))
    radar = RadarValues(ball_speed_mps=0.97 * SPEED_MPS, ball_speed_sigma_mps=0.5)
    f = fit(pos, flashes=_flashes(), radar=radar, **REPRODUCTION)
    assert f.ok and f.checks.radar_contradiction is True
    n, low, high, evidence, ambiguous = _spacing(f)
    assert n == 2 and ambiguous is True and evidence == ("radar",)  # (1, 6), (2, 7)
    assert low == pytest.approx(SPEED_MPS) and high == f.ball_speed_mps
    # With the correct flash numbers the radar excludes each other interval.
    good, _ = _shot((2, 7), (2, 7))
    f = fit(good, flashes=_flashes(), radar=radar, rest_count_independent=False)
    assert f.checks.radar_contradiction is False
    n, low, high, evidence, ambiguous = _spacing(f)
    assert (n, evidence, ambiguous) == (0, ("radar",), False)
    assert low == high == f.ball_speed_mps
    # Without its uncertainty the radar speed is not evidence (the rule of the fit).
    f = fit(pos, flashes=_flashes(), radar=RadarValues(ball_speed_mps=33.0), **REPRODUCTION)
    assert f.checks.radar_contradiction is None
    assert _spacing(f)[0] == 10 and _spacing(f)[3] == ()


def test_a_radar_that_excludes_each_pair_makes_the_fit_ambiguous():
    """The true flashes 1 and 3 of 4 get the numbers 2 and 3: twice the true speed. The first
    flash (rule 2b) excludes the pair (0, 3), and the radar or the first flash each other pair.
    The selected fit contradicts the radar too: it is not better than the others, thus the
    spacing is ambiguous with no other pair."""
    flashes = _flashes(4)
    pos, _ = _shot((1, 3), (2, 3), flashes=flashes, lead_m=0.6 * PERIOD_US * 1e-6 * SPEED_MPS)
    kw = {"flashes": flashes, "rest_count_independent": False}
    # A radar speed that no pair has.
    radar = RadarValues(ball_speed_mps=0.5 * SPEED_MPS, ball_speed_sigma_mps=0.5)
    f = fit(pos, radar=radar, **kw)
    assert f.ok and f.checks.radar_contradiction is True
    n, low, high, evidence, ambiguous = _spacing(f)
    assert (n, evidence, ambiguous) == (0, ("radar",), True)
    assert low == high == f.ball_speed_mps == pytest.approx(2 * SPEED_MPS)
    # A radar speed that agrees with the fit excludes the other pairs only.
    agree = RadarValues(ball_speed_mps=2 * SPEED_MPS, ball_speed_sigma_mps=0.5)
    f = fit(pos, radar=agree, **kw)
    assert f.checks.radar_contradiction is False
    n, _, _, evidence, ambiguous = _spacing(f)
    assert (n, evidence, ambiguous) == (0, ("radar",), False)


def test_a_contradiction_without_the_radar_does_not_make_the_fit_ambiguous():
    """The same rule does not apply to the microphone and to the launch window: with no other
    possible pair, the fit is not ambiguous."""
    flashes = _flashes(2)
    pos, launch_us = _shot((0, 1), (0, 1), flashes=flashes)
    f = fit(pos, flashes=flashes, mic_impact_us=launch_us - 5000.0)
    assert f.checks.mic_contradiction is True and f.checks.radar_contradiction is None
    assert _spacing(f)[0] == 0 and _spacing(f)[4] is False
    pos, _ = _shot((6, 7), (6, 7))
    f = fit(pos, flashes=_flashes(), rest_count_range=(7, 7))
    assert f.checks.launch_outside_window is True and f.checks.radar_contradiction is None
    assert _spacing(f)[0] == 0 and _spacing(f)[4] is False


def test_an_impact_time_keeps_the_pairs_from_the_true_first_flash():
    """The microphone tells the launch time to approximately one half of a period: only the
    flash 2 can be the first. It does not tell the second flash."""
    pos, launch_us = _shot((2, 7), (5, 7))
    impact = launch_us - AnalysisSettings().contact_half_us
    f = fit(pos, flashes=_flashes(), mic_impact_us=impact, **REPRODUCTION)
    assert f.ok and f.checks.mic_contradiction is True
    n, low, high, evidence, ambiguous = _spacing(f)
    assert n == 3 and ambiguous is True and evidence == ("microphone",)  # (2, 5), (2, 6), (2, 7)
    assert low == pytest.approx(SPEED_MPS) and high == f.ball_speed_mps
    # The microphone and the radar together: only the true pair.
    radar = RadarValues(ball_speed_mps=0.97 * SPEED_MPS, ball_speed_sigma_mps=0.5)
    f = fit(pos, flashes=_flashes(), mic_impact_us=impact, radar=radar, **REPRODUCTION)
    assert _spacing(f)[0] == 1 and _spacing(f)[3] == ("microphone", "radar")


def test_an_independent_count_does_not_tell_the_second_flash():
    """The count 2 and the flashes 2 and 7: the first flash is known, the second is not. The
    interval of one period is too fast (172 m/s)."""
    pos, _ = _shot((2, 7), (2, 7))
    f = fit(pos, flashes=_flashes(), rest_count_range=(2, 2))
    n, low, high, evidence, ambiguous = _spacing(f)
    assert n == 3 and ambiguous is True and evidence == ("rest_count",)  # (2, 4), (2, 5), (2, 6)
    assert low == f.ball_speed_mps and high == pytest.approx(SPEED_MPS * 5 / 2)


def test_an_independent_count_that_contradicts_the_fit_keeps_the_true_pairs():
    pos, _ = _shot((2, 7), (5, 7))
    f = fit(pos, flashes=_flashes(), rest_count_range=(2, 2))
    assert f.checks.launch_outside_window is True
    n, low, high, _, ambiguous = _spacing(f)
    assert n == 3 and ambiguous is True  # (2, 5), (2, 6), (2, 7)
    assert low == pytest.approx(SPEED_MPS) and high == f.ball_speed_mps


@pytest.mark.parametrize(
    "count",
    [
        {"rest_count_range": (4, 8)},  # the range of a saturated ball at rest
        {"rest_count_is_lower_limit": True},  # one count as a lower limit
    ],
)
def test_a_saturated_count_gives_a_lower_limit_only(count):
    """The true flashes 4 and 7: the pair (5, 7) is possible because the count has no upper
    limit; a pair that starts before the flash 4 is not."""
    pos, _ = _shot((4, 7), (4, 7))
    pos = BallPositions(
        pos.moving,
        BallAtRest(REST_M, np.eye(3) * SIGMA_M**2, None, "measured", "stereo", {}, 4),
        "stereo",
        None,
    )
    f = fit(pos, flashes=_flashes(), **count)
    n, low, high, evidence, ambiguous = _spacing(f)
    assert n == 2 and ambiguous is True and evidence == ("rest_count",)  # (4, 6), (5, 7)
    assert low == f.ball_speed_mps and high == pytest.approx(SPEED_MPS * 3 / 2)


def test_a_count_that_gives_no_limit_is_not_evidence():
    pos, _ = _shot((2, 7), (5, 7))
    for kw in ({}, {"rest_count_range": (0, 8)}):  # no count; a range of all counts
        f = fit(pos, flashes=_flashes(), **kw)
        assert _spacing(f)[0] == 10 and _spacing(f)[3] == ()


def test_without_a_ball_at_rest_only_the_speed_and_the_radar_apply():
    pos, launch_us = _shot((2, 7), (5, 7), rest=False)
    f = fit(pos, flashes=_flashes(), mic_impact_us=launch_us, rest_count_range=(5, 5))
    assert f.launch_us is None
    n, low, high, evidence, ambiguous = _spacing(f)
    assert n == 15 and ambiguous is True and evidence == ()
    assert low == pytest.approx(SPEED_MPS * 5 / 7) and high == f.ball_speed_mps
    radar = RadarValues(ball_speed_mps=SPEED_MPS, ball_speed_sigma_mps=0.5)
    f = fit(pos, flashes=_flashes(), radar=radar)
    assert _spacing(f)[0] == 3 and _spacing(f)[3] == ("radar",)


def test_the_launch_is_not_after_the_first_flash_of_the_pair():
    """A ball at rest after the first position (a wrong ball at rest): the launch time is after
    the flash ``a`` of each pair. Then no pair is possible, also without an independent count."""
    pos, _ = _shot((5, 7), (5, 7), lead_m=-0.02)
    f = fit(pos, flashes=_flashes(), rest_count_independent=False)
    assert f.ok and f.checks.launch_outside_window is True
    assert _spacing(f)[0] == 0 and _spacing(f)[4] is False


def test_intervals_that_are_not_equal_use_the_real_times():
    """The intervals 1000, 2000, 1500 and 2500 us: the pairs have different speeds, and a
    pair with an interval inside the tolerance of 5 % does not count."""
    times = [START_US + t for t in (0.0, 1000.0, 3000.0, 4500.0, 7000.0)]
    flashes = _flashes(times=times)
    pos, _ = _shot((2, 3), (2, 3), flashes=flashes)
    f = fit(pos, flashes=flashes, rest_count_independent=False)
    path = SPEED_MPS * 1500.0
    # The intervals of the other pairs from the flash 1 or later (rule 2b).
    dts = [2000, 3500, 6000, 4000, 2500]
    n, low, high, _, _ = _spacing(f)
    assert n == len(dts)
    assert low == pytest.approx(path / 6000) and high == f.ball_speed_mps
    # An interval 4 % longer gives a speed inside the tolerance: it does not count.
    near = _flashes(times=[START_US, START_US + 1000.0, START_US + 2040.0])
    pos, _ = _shot((0, 1), (0, 1), flashes=near, rest=False)
    f = fit(pos, flashes=near)
    assert _spacing(f)[0] == 1  # (0, 2) only
    f = fit(pos, flashes=near, settings=AnalysisSettings(spacing_speed_tolerance=0.01))
    assert _spacing(f)[0] == 2


def test_the_speed_limits_exclude_a_pair():
    pos, _ = _shot((5, 7), (5, 7))
    # From the flash 1 or later there are 21 pairs, 5 of them with the interval of the fit (2
    # periods). One period gives 68.8 m/s.
    f = fit(pos, flashes=_flashes(), rest_count_independent=False)
    assert _spacing(f)[0] == 21 - 5 and _spacing(f)[2] == pytest.approx(2 * SPEED_MPS)
    limits = AnalysisSettings(fit_speed_max_mps=60.0, fit_speed_min_mps=15.0)
    f = fit(pos, flashes=_flashes(), rest_count_independent=False, settings=limits)
    # Now without one period (6 pairs) and without 5 and 6 periods (2 + 1 pairs).
    assert _spacing(f)[0] == 21 - 5 - 6 - 3
    assert _spacing(f)[1] == pytest.approx(SPEED_MPS / 2) and _spacing(f)[2] == f.ball_speed_mps


def test_cases_that_are_not_examined():
    flashes = _flashes()
    # 3 positions.
    pos, _ = _shot((2, 4, 7), (2, 4, 7))
    _assert_not_examined(fit(pos, flashes=flashes))
    # No flashes, or the flashes of another frame only.
    pos, _ = _shot((2, 7), (5, 7))
    _assert_not_examined(fit(pos))
    _assert_not_examined(fit(pos, flashes=_flashes(frame=1)))
    # The two positions are in different frames.
    late = _flashes(times=[START_US + 14_000.0], frame=1)
    two = BallPositions(
        (pos.moving[0], _shot((0,), (0,), flashes=late)[0].moving[0]), None, "stereo", None
    )
    moved = BallPosition(
        1,
        late[0].t_us,
        two.moving[0].p_unit_m + DIRECTION * 0.2,
        np.eye(3) * 1e-8,
        "stereo",
        0.0,
        frame=1,
    )
    f = fit(BallPositions((two.moving[0], moved), None, "stereo", None), flashes=(*flashes, *late))
    assert f.ok and f.n_positions == 2
    _assert_not_examined(f)
    # A rejected fit gives no value.
    fast, _ = _shot((2, 7), (6, 7))
    f = fit(fast, flashes=flashes)
    assert f.status == "rejected" and f.reason == "speed"
    _assert_not_examined(f)


def test_a_position_that_is_not_usable_leaves_two_positions():
    pos, _ = _shot((2, 4, 7), (2, 4, 7))
    bad = BallPosition(4, float("nan"), REST_M, np.eye(3), "stereo", 0.0)
    f = fit(
        BallPositions((pos.moving[0], bad, pos.moving[2]), pos.at_rest, "stereo", None),
        flashes=_flashes(),
    )
    assert f.n_positions == 2 and _spacing(f)[0] is not None


def test_two_flashes_in_the_frame_have_no_other_pair():
    flashes = _flashes(2)
    pos, _ = _shot((0, 1), (0, 1), flashes=flashes)
    assert _spacing(fit(pos, flashes=flashes))[0] == 0


def test_the_argument_changes_only_the_examination():
    """``rest_count_independent`` has the default True, and it changes only the new fields."""
    pos, _ = _shot((2, 7), (5, 7))
    kw = {"flashes": _flashes(), "rest_count_range": (5, 5)}
    default = fit(pos, **kw)
    true = fit(pos, **kw, rest_count_independent=True)
    false = fit(pos, **kw, rest_count_independent=False)
    assert _spacing(default) == _spacing(true)
    assert _spacing(true)[0] < _spacing(false)[0]
    for name in FitChecks.__dataclass_fields__:
        if not name.startswith("spacing_"):
            assert getattr(true.checks, name) == getattr(false.checks, name), name
    assert true.ball_speed_mps == false.ball_speed_mps and true.launch_us == false.launch_us


#: The numbers of the fit before issue #415 (the code of commit 5a0d6a40) for the shots of the
#: test below: status, speed, its sigma, launch time, its sigma, chi2_per_dof, velocity (3),
#: rest_miss_chi2, launch_lead_z, mic_launch_z, radar_ball_z.
BEFORE = {
    (2, 3, 5, 7): (
        "ok",
        (34.393346097249214, 0.07572053243464838, 503236.70196057344, 3.7242140714162404),
        7.820978690728921,
        (33.63665518921386, -7.174710290415854, -0.03486682808715351),
        (1.3867833394784055, 70.69895402828837, 0.34440635487246296, 2.755276005546645),
    ),
    (2, 4, 7): (
        "rejected",
        (34.41397129343499, 0.07637001833242131, 503237.838170529, 3.920264599250279),
        14.040061496443235,
        (33.651284984039904, -7.2050230882193835, 0.009022556390959518),
        (0.20976126983484988, 66.87350377348062, 0.3481905309697375, 2.7955215030334974),
    ),
    (2, 7): (
        "ok",
        (34.37767201354205, 0.07706813042049775, 503234.16245906573, 4.177658182295097),
        None,
        (33.62542032238577, -7.1519744946931985, -0.06857142857141155),
        (6.3770239134423, 63.63314788674872, 0.3359353160468767, 2.72318521371896),
    ),
}


@pytest.mark.parametrize("true", sorted(BEFORE))
def test_the_numbers_of_the_selected_fit_do_not_change(true):
    pos, launch_us = _shot(true, true)
    noise = np.array([1e-4, -2e-4, 3e-4])
    moving = tuple(
        replace(p, p_unit_m=p.p_unit_m + noise * (-1) ** k) for k, p in enumerate(pos.moving)
    )
    f = fit(
        replace(pos, moving=moving),
        np.array([0.0, -1.0, 0.0]),
        flashes=_flashes(),
        mic_impact_us=launch_us - 300.0,
        radar=RadarValues(ball_speed_mps=33.0, ball_speed_sigma_mps=0.5),
        scale_sigma_ratio=0.002,
        rest_count_range=(1, 2),
    )
    status, values, chi2, velocity, evidence = BEFORE[true]
    c = f.checks
    assert f.status == status and f.n_positions == len(true)
    speed = (f.ball_speed_mps, f.ball_speed_sigma_mps, f.launch_us, f.launch_sigma_us)
    assert speed == pytest.approx(values, rel=1e-9)
    assert f.chi2_per_dof == (None if chi2 is None else pytest.approx(chi2, rel=1e-7))
    np.testing.assert_allclose(f.v_unit_mps, velocity, rtol=1e-7)
    assert (
        c.rest_miss_chi2,
        c.launch_lead_z,
        c.mic_launch_z,
        c.radar_ball_z,
    ) == pytest.approx(evidence, rel=1e-6)
    window = (c.launch_window_lo_us, c.launch_window_hi_us, c.flash_period_us, c.launch_window_z)
    assert window == (START_US, START_US + 2 * PERIOD_US, PERIOD_US, 0.0)
    assert c.launch_outside_window is False
    if len(true) > 2:
        _assert_not_examined(f)
    else:
        # The radar and the microphone leave only the true interval and the true first flash.
        assert _spacing(f)[0] == 0 and _spacing(f)[3] == ("rest_count", "microphone", "radar")


# ---------------------------------------------------------------- rule 2b: the first flash

#: The default pattern of the firmware: 3 flashes, 1 at rest and 2 of the moving ball.
DEFAULT_TIMES = [START_US, START_US + 1500.0, START_US + 3000.0]


@pytest.mark.parametrize("speed", [20.0, 34.4, 60.0])
@pytest.mark.parametrize("sigma_m", [1e-4, 1e-3])
def test_the_default_pattern_with_a_merged_ball_at_rest(speed, sigma_m):
    """The correct flashes 1 and 2, and a count that is not independent. The pair (0, 2) has
    twice the interval, thus twice the lead: its launch is always before the flash 0. The
    tolerance of 3 sigma keeps the pair only for a launch just before the flash 1. The lead and
    its sigma have the same scale: the limit is ``launch_lead_z`` 3 of the selected fit."""
    flashes = _flashes(times=DEFAULT_TIMES)
    kept = []
    phases = range(5, 1500, 5)  # the time from the launch to the flash 1 (us)
    for phase in phases:
        pos, _ = _shot((1, 2), (1, 2), speed=speed, lead_m=speed * phase * 1e-6, flashes=flashes)
        cov = np.eye(3) * sigma_m**2
        pos = replace(
            pos,
            moving=tuple(replace(p, p_unit_cov=cov) for p in pos.moving),
            at_rest=replace(pos.at_rest, p_unit_cov=cov),
        )
        f = fit(pos, flashes=flashes, rest_count_range=(1, 1), rest_count_independent=False)
        assert f.ok and f.ball_speed_mps == pytest.approx(speed)
        assert _spacing(f)[0] == (1 if f.checks.launch_lead_z <= 3.0 else 0), phase
        assert _spacing(f)[3] == ()
        if f.checks.spacing_ambiguous:
            kept.append(phase)
    # The phases that stay ambiguous are those just before the flash 1, and no others.
    assert kept == list(phases)[: len(kept)]
    limit = max(kept, default=0)
    print(f"\n{speed} m/s, {sigma_m * 1e3:g} mm: ambiguous up to {limit} us of 1500 us")
    # The limit from the error model: the launch time comes from the ball at rest and from the
    # line through the two positions, extended back by the part ``x`` of the interval.
    x = np.array(phases) / 1500.0
    sigma_us = sigma_m / speed * 1e6 * np.sqrt(1.0 + (1.0 + x) ** 2 + x**2)
    predicted = np.array(phases)[np.array(phases) <= 3.0 * sigma_us]
    assert limit == pytest.approx(predicted.max(initial=0), abs=5.0)


@pytest.mark.parametrize("independent", [True, False])
def test_the_launch_of_a_pair_is_not_before_the_first_flash(independent):
    """The true flashes 1 and 2 of 5; the pair (1, k) has the lead (k - 1) x the lead of the
    fit. With a lead of 0.45 periods the pair (1, 3) launches just after the flash 0 (0.9
    periods) and the pair (1, 4) before it (1.35 periods)."""
    flashes = _flashes(5)
    lead_us = 0.45 * PERIOD_US
    pos, _ = _shot((1, 2), (1, 2), lead_m=SPEED_MPS * lead_us * 1e-6, flashes=flashes)
    count = {"rest_count_range": (1, 1)} if independent else {}
    f = fit(pos, flashes=flashes, rest_count_independent=independent, **count)
    n, low, _, evidence, _ = _spacing(f)
    assert evidence == (("rest_count",) if independent else ())
    assert low == pytest.approx(SPEED_MPS / 2)  # (1, 3); (1, 4) would give a third
    # With the count 1 only (1, 3); without it also (2, 4). (0, k) is before the first flash.
    assert n == (1 if independent else 2)


def test_the_first_flash_does_not_apply_without_a_ball_at_rest_in_the_frame():
    flashes = _flashes(times=DEFAULT_TIMES)
    pos, _ = _shot((1, 2), (1, 2), flashes=flashes)
    assert _spacing(fit(pos, flashes=flashes, rest_count_independent=False))[0] == 0
    # No ball at rest: the pair (0, 2) is possible.
    none, _ = _shot((1, 2), (1, 2), flashes=flashes, rest=False)
    assert _spacing(fit(none, flashes=flashes, rest_count_independent=False))[0] == 1
    # Flashes of an earlier frame: the ball at rest is possibly from that frame.
    earlier = _flashes(times=[START_US - 40_000.0], frame=-1)
    f = fit(pos, flashes=(*earlier, *flashes), rest_count_independent=False)
    assert _spacing(f)[0] == 1


def test_a_count_of_0_contradicts_the_ball_at_rest_and_is_not_used():
    """The count 0 tells a launch before the first flash, rule 2b a launch after it. Together
    they would exclude each pair, and the spacing would look certain."""
    pos, _ = _shot((2, 7), (5, 7))
    f = fit(pos, flashes=_flashes(), rest_count_range=(0, 0))
    assert f.checks.launch_outside_window is True
    assert _spacing(f)[0] == 10 and _spacing(f)[3] == ()


# ---------------------------------------------------------------- the flash lists (issue #562)


#: The frames of a stream window: saved frame to flash numbers.
STREAM = {15: (0, 1), 16: (2, 3), 17: (4, 5), 18: (6,)}


def _image(cam: str, frame: int, x: float, flash: int | None) -> BallImage:
    obs = BallObservation(
        cam, 0, x, 400.0, 45.0, 0.5, 1.0, 1.0, 20.0, 0.0, 360.0, False, image_frame=frame
    )
    return BallImage(obs, flash is None, flash, None if flash is None else _flashes()[flash].t_us)


def _stream_fit(
    true: tuple[int, ...],
    given: tuple[int, ...],
    *,
    pair: tuple[int, int] = (0, 1),
    rest: tuple[int, ...] = (),
    lists: dict[int, tuple[int, ...]] = STREAM,
    cameras: str = "ab",
    lead_m: float = LEAD_M,
    speed: float = SPEED_MPS,
    launch: bool = True,
    **more: Any,
) -> BallFit:
    """The fit of the 2 images ``pair`` of the moving images, which are at the flashes ``true``
    and get the numbers ``given``. ``rest``: the saved frames that show the ball at rest.
    ``launch`` false: the ball at rest has no position, thus the fit has no launch time."""
    n = max(k for own in lists.values() for k in own) + 1
    frame_of = {k: saved for saved, own in lists.items() for k in own}
    assert all(frame_of[t] == frame_of[g] for t, g in zip(true, given, strict=True))
    pos, _ = _shot(
        tuple(true[k] for k in pair),
        tuple(given[k] for k in pair),
        speed=speed,
        lead_m=lead_m,
        flashes=_flashes(n),
    )
    moving, at_rest = {}, {}
    for cam in "ab":
        shown = [_image(cam, frame_of[g], 100.0 * k, g) for k, g in enumerate(given)]
        moving[cam] = tuple(shown) if cam in cameras else ()
        views = [_image(cam, f, -50.0, None).obs for f in rest] if cam in cameras else []
        at_rest[cam] = (
            BallImage(replace(views[0], other_frames=tuple(views[1:])), True, None, None)
            if views
            else None
        )
    used = tuple(
        replace(p, images={c: moving[c][k] for c in cameras})
        for p, k in zip(pos.moving, pair, strict=True)
    )
    found = Association(
        flashes=_flashes(n), at_rest=at_rest, flashes_at_rest=None, moving=moving, pairs=(),
        club={"a": (), "b": ()}, rejected=(), ambiguous=False,
    )  # fmt: skip
    return fit(
        replace(pos, moving=used, at_rest=pos.at_rest if launch else None),
        flashes=_flashes(n),
        association=found,
        flash_frames={c: lists for c in cameras},
        **{"rest_count_independent": False, **more},
    )


def test_two_images_in_a_frame_of_two_flashes_have_its_two_flashes():
    """The images at the flashes 4 and 5 are in one frame, thus the image of flash 5 cannot have
    the number 4: the time to flash 6 is certain."""
    f = _stream_fit((4, 5, 6), (4, 5, 6), pair=(1, 2))
    assert _spacing(f) == (0, f.ball_speed_mps, f.ball_speed_mps, ("flash_lists",), False)
    # The same positions without the lists.
    pos, _ = _shot((5, 6), (5, 6), flashes=_flashes(7))
    assert fit(pos, flashes=_flashes(7), rest_count_independent=False).checks.spacing_ambiguous


@pytest.mark.parametrize("cameras", ["a", "b", "ab"])
def test_a_ball_at_rest_in_the_frame_of_the_first_image_uses_a_flash(cameras):
    """Shot 17 of issue #562: a frame with the flashes 4 and 5 shows the ball at rest and one
    moving image. Flash 4 lit the ball at rest, thus the moving image has flash 5."""
    kw = {"lead_m": 0.5 * PERIOD_US * 1e-6 * SPEED_MPS, "cameras": cameras}
    f = _stream_fit((5, 6), (5, 6), rest=(15, 16, 17), **kw)
    assert _spacing(f)[0] == 0 and _spacing(f)[4] is False
    # If no image shows the ball at rest there, the number can be 4: half of the speed.
    f = _stream_fit((5, 6), (5, 6), rest=(15, 16), **kw)
    n, low, high, _, ambiguous = _spacing(f)
    assert n == 1 and ambiguous is True
    assert low == pytest.approx(SPEED_MPS / 2) and high == f.ball_speed_mps


def test_the_flash_of_the_ball_at_rest_is_not_the_flash_of_a_moving_image():
    """The same shot without a launch time: only the sequence of the images is evidence."""
    f = _stream_fit((5, 6), (5, 6), rest=(15, 16, 17), launch=False)
    assert f.launch_us is None and _spacing(f)[0] == 0 and _spacing(f)[4] is False
    f = _stream_fit((5, 6), (5, 6), rest=(15, 16), launch=False)
    assert _spacing(f)[0] == 1 and _spacing(f)[4] is True


@pytest.mark.parametrize("moved_mm", [0.0, 1.0, 2.0, 3.0, 4.0, 5.0])
@pytest.mark.parametrize("speed", [8.0, 12.0, 20.0])
def test_a_ball_that_moved_a_little_in_the_last_frame_of_the_ball_at_rest(moved_mm, speed):
    """Finding 1 of the review of pull request #570. The ball leaves shortly before flash 2, and
    its image there is less than a quarter radius from the ball at rest: the two images are one
    object. The true flashes 4 and 6 get the numbers 5 and 6, twice the true speed: the true pair
    has a launch before flash 2, and it is still possible."""
    lead_m = 2 * PERIOD_US * 1e-6 * speed + moved_mm * 1e-3
    f = _stream_fit((4, 6), (5, 6), rest=(15, 16), speed=speed, lead_m=lead_m)
    assert f.ok and f.ball_speed_mps == pytest.approx(2 * speed, rel=0.01)
    _, low, _, _, ambiguous = _spacing(f)
    assert ambiguous is True and low == pytest.approx(speed, rel=0.01)


def test_the_count_of_the_flashes_at_rest_is_no_evidence_with_the_lists():
    """The light of other flashes makes the count of the flashes at rest too large: a count of 5
    excludes the true flashes 4 and 6. The other evidence is not enough, thus no speed is sure."""
    f = _stream_fit(
        (4, 6), (5, 6), rest=(15, 16), rest_count_independent=True, rest_count_range=(5, 5)
    )
    n, low, _, evidence, ambiguous = _spacing(f)
    assert n == 1 and ambiguous is True and low == pytest.approx(SPEED_MPS)
    assert evidence == ("flash_lists",)


def test_a_wrong_flash_number_inside_its_frame_is_ambiguous():
    """The true flashes 4 and 6 get the numbers 5 and 6: twice the true speed."""
    f = _stream_fit((4, 6), (5, 6), rest=(15, 16))
    assert f.ok and f.ball_speed_mps == pytest.approx(2 * SPEED_MPS)
    n, low, _, _, ambiguous = _spacing(f)
    assert n == 1 and ambiguous is True and low == pytest.approx(SPEED_MPS)


def test_the_first_lit_frame_does_not_tell_that_a_ball_flash_lit_the_ball_at_rest():
    """The club flashes come before the first ball flash and can be in its frame: they can light
    the ball at rest there. The true flashes 0 and 2 get the numbers 1 and 2."""
    lists = {15: (0, 1), 16: (2,)}
    f = _stream_fit((0, 2), (1, 2), rest=(15,), lists=lists)
    n, low, _, _, ambiguous = _spacing(f)
    assert n == 1 and ambiguous is True and low == pytest.approx(SPEED_MPS)


def test_an_object_that_stays_after_the_launch_is_not_the_ball_at_rest():
    """Frame 18 shows it too, after the first moving image."""
    f = _stream_fit((4, 6), (5, 6), rest=(16, 17, 18))
    assert _spacing(f)[4] is True


def test_no_wrong_speed_without_the_ambiguity_with_any_frames():
    """Random frames, launches, lost images and lost frames of the ball at rest: if the fit has
    numbers that give a wrong speed, the true numbers are always one of the possible pairs."""
    rng = np.random.default_rng(562)
    wrong = right = certain = 0
    for _ in range(600):
        lists, k = {}, 0
        while k < 7:
            size = int(rng.integers(1, 4))
            lists[15 + len(lists)] = tuple(range(k, min(k + size, 7)))
            k += size
        first = int(rng.integers(0, 6))  # the first flash after the launch
        seen = [n for n in range(first, 7) if rng.uniform() > 0.3]
        if len(seen) < 2:
            continue
        given: list[int] = []
        for n in seen:  # any increasing numbers in the frames
            own = next(v for v in lists.values() if n in v)
            free = [g for g in own if not given or g > given[-1]]
            if free:
                given.append(int(rng.choice(free)))
        if len(given) < len(seen):
            continue
        rest = [f for f, own in lists.items() if own[0] < first and rng.uniform() > 0.3]
        lead_m = float(rng.uniform(0.02, 0.98)) * PERIOD_US * 1e-6 * SPEED_MPS
        if first < seen[0] and rng.uniform() < 0.5:
            # The image of the first flash after the launch is still at the place of the ball at
            # rest (less than a quarter radius from it): its frame shows the ball at rest too.
            lead_m = float(rng.uniform(0.0, 5e-3))
            rest = sorted({*rest, *(f for f, own in lists.items() if first in own)})
        lead_m += (seen[0] - first) * PERIOD_US * 1e-6 * SPEED_MPS
        i, j = sorted(rng.choice(len(seen), 2, replace=False).tolist())
        lead_m += (seen[i] - seen[0]) * PERIOD_US * 1e-6 * SPEED_MPS
        f = _stream_fit(
            tuple(seen), tuple(given), pair=(i, j), rest=tuple(rest), lists=lists, lead_m=lead_m
        )
        if not f.ok:
            continue
        if abs(f.ball_speed_mps / SPEED_MPS - 1.0) > 0.05:
            wrong += 1
            assert f.checks.spacing_ambiguous is True, (lists, seen, given, rest)
        else:
            right += 1
            certain += f.checks.spacing_ambiguous is False
    assert wrong > 50 and right > 100 and certain > 0.4 * right


def test_without_lists_the_examination_does_not_change():
    pos, _ = _shot((2, 7), (5, 7))
    kw = {"flashes": _flashes(), **REPRODUCTION}
    found = Association(
        flashes=_flashes(), at_rest={"a": None, "b": None}, flashes_at_rest=None,
        moving={"a": (), "b": ()}, pairs=(), club={"a": (), "b": ()}, rejected=(), ambiguous=False,
    )  # fmt: skip
    for lists in (None, {}, {"a": STREAM}):  # no camera of the positions has lists
        assert _spacing(fit(pos, association=found, flash_frames=lists, **kw)) == _spacing(
            fit(pos, **kw)
        )
