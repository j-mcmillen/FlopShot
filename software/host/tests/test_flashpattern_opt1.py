"""Tests of option 1 of the flash pattern study (issue #286;
``flopshot.synth.study.flashpattern.opt1``; contract
``software/docs/vision-flash-pattern-study/contract.md``). No test renders an image."""

from __future__ import annotations

import math

import pytest

from flopshot.synth.sets import plan as plans
from flopshot.synth.study.flashpattern import common as c
from flopshot.synth.study.flashpattern import opt1


@pytest.mark.light
def test_the_variants_obey_the_limits_and_the_safety_range() -> None:
    names = [v.name for v in opt1.VARIANTS]
    assert len(names) == len(set(names))
    for v in opt1.VARIANTS:
        assert v.option == "opt1"
        assert v.name.startswith("opt1-")
        for p in v.all_patterns:
            assert c.pattern_problems(p) == []
            assert len(p) == 1  # one frame
            assert len(set(c.intervals(p))) == 1  # equal intervals
            # Each step is in the range of docs/safety.md section 2.4: no new calculation.
            assert c.in_safety_2_4(p)
    for v in opt1.TABLES:
        assert v.uses_radar
        assert len(v.steps) <= 4
        assert v.steps[-1] == (math.inf, c.TODAY)


@pytest.mark.light
def test_the_steps_of_the_tables() -> None:
    t3x4, t3, t4 = opt1.T3X4, opt1.T3, opt1.T4
    assert t3x4.select(11.99) == opt1.P8500
    assert t3x4.select(12.0) == opt1.P4400
    assert t3x4.select(24.99) == opt1.P4400
    assert t3x4.select(25.0) == c.TODAY
    assert t3.select(5.0) == opt1.P7500
    assert t3.select(20.0) == opt1.P4400
    assert t4.select(19.99) == opt1.P4400
    assert t4.select(20.0) == opt1.P2500
    assert t4.select(25.0) == c.TODAY
    assert t3x4.pattern_text() == (
        "12.0:0 8500 17000 25500 34000 42500 51000 59500;"
        "25.0:0 4400 8800 13200 17600 22000 26400;"
        "inf:0 1750 3500 5250 7000 8750 10500 12250"
    )
    # The fallbacks: slowest is the slow step; fixed-unequal is the pattern opt2-mix8 of option 2
    # (join step), measured in the rows of opt2-mix8.
    assert t3x4.fallback("slowest") == opt1.P8500
    assert t3.fallback("slowest") == opt1.P7500
    assert t4.fallback("slowest") == opt1.P8500
    assert t3.fallback("today") == c.TODAY
    assert t3.fallback("fixed-unequal") == opt1.FIXED_UNEQUAL


@pytest.mark.light
def test_the_exposure_of_the_longest_pattern() -> None:
    # t3: its longest step is 200 + 30 000 + 12 us. The row also contains the fallback
    # fixed-unequal (opt2-mix8: 200 + 30 250 + 12 us). Step 2^-5 s, ambient factor 2.
    row = c.variant_row(opt1.T3)
    assert (row["exposure_us"], row["exposure_log2"], row["ambient_factor"]) == (
        "30462",
        "-5",
        "2.0000",
    )
    # t3x4 and t4: 200 + 59 500 + 12 us, step 2^-4 s, ambient factor 4.
    for v in (opt1.T3X4, opt1.T4):
        row = c.variant_row(v)
        assert (row["exposure_us"], row["exposure_log2"], row["ambient_factor"]) == (
            "59712",
            "-4",
            "4.0000",
        )
        assert row["in_safety_2_4"] == "yes"
        assert row["flash_count_max"] == "8"
        assert row["gap_min_us"] == "1750"


@pytest.mark.light
def test_the_steps_of_the_chips_with_the_exact_club_speed() -> None:
    # The ball speed of a chip is 1.00 to 1.15 times its club speed. With the exact club
    # speed, the step of the ball between two images after the impact is 0.8 to 3.8 ball
    # diameters for each chip (today: 0.21 to 1.35).
    sp = plans.plan_set("chips", "full")[0]
    for v in opt1.TABLES:
        for shot in sp.shots:
            assert 1.0 <= shot.ball_speed_mps / shot.club_speed_mps <= 1.15
            p = v.select(shot.club_speed_mps)
            step = c.step_d(shot.ball_speed_mps, c.intervals(p)[0])
            assert 0.8 <= step <= 3.8, (v.name, shot.ball_speed_mps, step)


@pytest.mark.light
def test_the_runs() -> None:
    cases = {
        (v.name, t, rc, s)
        for spec in opt1.RUNS
        for v in spec.variants
        for s in spec.sets
        for t in spec.timings
        for rc in c.radar_cases_of(v, t, spec.radar_cases)
    }
    # The fallbacks today and fixed-unequal are not run by this option.
    assert not any(rc in ("absent-today", "absent-fixed-unequal") for _n, _t, rc, _s in cases)
    for name in ("opt1-t3x4", "opt1-t3"):
        for t in ("radar", "mic", "mic-late"):
            assert (name, t, "absent-slowest", "chips") in cases
    for v in opt1.TABLES:
        for rc in ("exact", "err10", "err20"):
            assert (v.name, "radar", rc, "chips") in cases
    for v in opt1.TABLES:
        for s in opt1.CONTROL_SETS:
            for rc in ("exact", "err20", "absent-slowest"):
                assert (v.name, "radar", rc, s) in cases
    controls = [spec for spec in opt1.RUNS if set(spec.sets) == set(opt1.CONTROL_SETS)]
    assert controls and all(spec.count == 10 for spec in controls)
    # The main variant runs first.
    assert opt1.RUNS[0].variants == (opt1.T3X4,)
