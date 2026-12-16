"""Tests of option 2 of the flash pattern study (issues #98 and #286; contract
``software/docs/vision-flash-pattern-study/contract.md``): one fixed pattern with different
intervals. No render."""

from __future__ import annotations

import pytest

from flopshot.synth.study.flashpattern import common as c
from flopshot.synth.study.flashpattern import opt2


@pytest.mark.light
def test_the_variants_obey_the_limits_of_the_contract() -> None:
    for v in opt2.VARIANTS:
        assert v.option == "opt2" and v.name.startswith("opt2-")
        assert not v.uses_radar and v.extra_delay_us == 0
        assert len(v.all_patterns) == 1
        frames = v.all_patterns[0]
        assert len(frames) == 1  # one frame for each shot
        assert c.pattern_problems(frames) == []
        assert v.select(None) == v.select(20.0) == frames


@pytest.mark.light
def test_the_intervals_increase() -> None:
    for v in opt2.VARIANTS:
        iv = c.intervals(v.all_patterns[0])
        assert len(set(iv)) > 1
        assert all(b >= a for a, b in zip(iv, iv[1:], strict=False))


@pytest.mark.light
def test_safety_range_and_exposure() -> None:
    # (in docs/safety.md section 2.4, exposure us, log2 step, ambient factor)
    expected = {
        "opt2-geo8": (True, 30712, -5, 2.0),
        "opt2-geo10": (False, 60212, -4, 4.0),
        "opt2-dense9": (False, 30712, -5, 2.0),
    }
    for v in opt2.VARIANTS:
        frames = v.all_patterns[0]
        safe, us, lg, amb = expected[v.name]
        assert c.in_safety_2_4(frames) is safe
        assert c.exposure(frames) == ((us,), (lg,), amb)


@pytest.mark.light
def test_the_fallback_fixed_unequal() -> None:
    assert opt2.FIXED_UNEQUAL in {v.all_patterns[0] for v in opt2.VARIANTS}
    assert c.pattern_problems(opt2.FIXED_UNEQUAL) == []
    assert c.in_safety_2_4(opt2.FIXED_UNEQUAL)
    # A step table of another option can use it as its fallback.
    t = c.step_table(
        "opt2-check",
        "opt2",
        "check",
        [(float("inf"), c.TODAY)],
        fallbacks={"fixed-unequal": opt2.FIXED_UNEQUAL},
    )
    assert t.fallback("fixed-unequal") == opt2.FIXED_UNEQUAL


@pytest.mark.light
def test_the_runs() -> None:
    screen, mic, control = opt2.RUNS
    assert screen.variants == opt2.VARIANTS
    assert screen.timings == ("radar",) and screen.sets == ("chips",)
    assert mic.timings == ("mic", "mic-late") and mic.sets == ("chips",)
    assert control.sets == ("full-wedges", "full-driver") and control.count == 10
    assert control.timings == ("radar",)
    for spec in opt2.RUNS:
        assert spec.distances == (0.5, 0.7)
        assert spec.radar_cases == ("none",)
        assert all(v in opt2.VARIANTS for v in spec.variants)


@pytest.mark.light
def test_a_session_has_the_offsets_of_the_pattern() -> None:
    # The record of the generator gets the offsets (flash_offsets_us), not count and period.
    b = c.build_session(opt2.V_GEO8, "chips", 0.5, "radar", "none", count=3, scale=0.25)
    for item, ctx in zip(b.spec.items, b.contexts, strict=True):
        assert item.pattern.offsets() == opt2.GEO8[0]
        assert item.pattern.offsets_us == opt2.GEO8[0]
        assert item.pattern.first_us == ctx.first_us
