"""Tests of option 2 of the flash pattern study (issues #98 and #286; contract
``software/docs/vision-flash-pattern-study/contract.md``): one fixed pattern with different
intervals. No render."""

from __future__ import annotations

import numpy as np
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
        assert iv[-1] > 3 * iv[0]


def _shift_misfit(offsets: tuple[int, ...], k: int, s: int) -> float:
    """3 images at the flashes k, k + 1, k + 2 of a ball at a constant speed (positions = the
    times); a rival gives them the flashes k + s to k + 2 + s. The RMS residual of a straight
    line through (rival time, position), relative to the mean step."""
    t = np.array(offsets[k : k + 3], dtype=float)
    tau = np.array(offsets[k + s : k + 3 + s], dtype=float)
    a = np.vstack([np.ones(3), tau]).T
    coef, *_ = np.linalg.lstsq(a, t, rcond=None)
    rms = float(np.sqrt(np.mean((t - a @ coef) ** 2)))
    return rms / float(np.mean(np.diff(t)))


@pytest.mark.light
def test_a_geometric_series_cannot_tell_a_shift_of_the_flash_numbers() -> None:
    # The cause of the failures of opt2-geo8 and opt2-geo10 (report section 3): with a
    # geometric series, the images of 3 flashes fit a shift of the flash numbers exactly (with
    # another speed). The patterns opt2-mix8 and opt2-mix10 have different ratios: each shift
    # of 1 to 3 flashes gives a residual of 3 % of the step or more.
    def worst(offsets: tuple[int, ...]) -> float:
        n = len(offsets)
        return min(
            _shift_misfit(offsets, k, s)
            for k in range(n - 2)
            for s in (-3, -2, -1, 1, 2, 3)
            if k + s >= 0 and k + s + 2 < n
        )

    assert worst(opt2.GEO8[0]) < 0.01
    assert worst(opt2.GEO10[0]) < 0.01
    assert worst(opt2.MIX8[0]) >= 0.03
    assert worst(opt2.MIX10[0]) >= 0.03


@pytest.mark.light
def test_safety_range_and_exposure() -> None:
    # (in docs/safety.md section 2.4, exposure us, log2 step, ambient factor)
    expected = {
        "opt2-geo8": (True, 30712, -5, 2.0),
        "opt2-geo10": (False, 60212, -4, 4.0),
        "opt2-mix8": (True, 30462, -5, 2.0),
        "opt2-mix10": (False, 60212, -4, 4.0),
    }
    for v in opt2.VARIANTS:
        frames = v.all_patterns[0]
        safe, us, lg, amb = expected[v.name]
        assert c.in_safety_2_4(frames) is safe
        assert c.exposure(frames) == ((us,), (lg,), amb)


@pytest.mark.light
def test_the_fallback_fixed_unequal() -> None:
    assert opt2.FIXED_UNEQUAL == opt2.MIX8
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
    b = c.build_session(opt2.V_MIX8, "chips", 0.5, "radar", "none", count=3, scale=0.25)
    for item, ctx in zip(b.spec.items, b.contexts, strict=True):
        assert item.pattern.offsets() == opt2.MIX8[0]
        assert item.pattern.offsets_us == opt2.MIX8[0]
        assert item.pattern.first_us == ctx.first_us
