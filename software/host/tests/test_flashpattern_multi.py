"""Tests of the option ``multi`` of the flash pattern study (the pattern of today in frame 0 and
always more frames after it; ``flopshot.synth.study.flashpattern.multi``). No test renders a
set: the tests are in the tier "Light"."""

from __future__ import annotations

from pathlib import Path

import pytest

from flopshot.synth.study.flashpattern import common as c
from flopshot.synth.study.flashpattern import multi, opt3
from flopshot.synth.study.flashpattern.__main__ import OPTIONS


@pytest.mark.light
def test_after_today_puts_the_later_frames_one_period_apart() -> None:
    p = multi.after_today((0, 4000), 2, 16_000)
    assert p == (c.TODAY[0], (16_000, 20_000), (32_000, 36_000))
    assert multi.after_today((0,), 0) == c.TODAY


@pytest.mark.light
def test_the_patterns_of_the_variants() -> None:
    want = {
        "multi-1x4": (12, 1, 4, 4000),
        "multi-2x4": (16, 2, 4, 4000),
        "multi-4x2": (16, 4, 2, 6000),
        "multi-3x4": (20, 3, 4, 4000),
    }
    names = [v.name for v in multi.VARIANTS]
    assert len(names) == len(set(names))
    assert set(want) <= set(names)
    for v in multi.VARIANTS:
        assert v.option == "multi" and not v.uses_radar
        assert v.render_and_analyse is multi.render_and_analyse
        (p,) = v.all_patterns
        # Frame 0 is always the pattern of today.
        assert p[0] == c.TODAY[0]
        # The frame period is 16 000 us, first flash to first flash.
        assert all(fr[0] == j * multi.PERIOD_US for j, fr in enumerate(p))
        if v.name in want:
            count, later, flashes, interval = want[v.name]
            assert c.flash_count(p) == count
            assert len(p) == 1 + later
            for fr in p[1:]:
                assert len(fr) == flashes
                assert all(b - a == interval for a, b in zip(fr, fr[1:], strict=False))
        # All rules of the firmware except the count; each frame exposure (one log2 step) ends
        # before the next camera trigger.
        assert c.pattern_problems(p, count_max=v.count_limit) == []
        for k in range(len(p) - 1):
            step = 2.0 ** c.frame_exposure(p, k)[1] * 1e6
            assert p[k][0] + step <= p[k + 1][0]
        # Only a pattern above the firmware limit gets a larger limit.
        if c.flash_count(p) <= 16:
            assert v.count_limit == 16 and c.pattern_problems(p) == []
        else:
            assert v.count_limit == c.flash_count(p)
            assert c.pattern_problems(p) == [f"{c.flash_count(p)} flashes: 16 or fewer"]


@pytest.mark.light
def test_the_variant_rows() -> None:
    rows = {v.name: c.variant_row(v) for v in multi.VARIANTS}
    r = rows["multi-2x4"]
    assert r["frames"] == "3"
    assert r["flash_count_max"] == "16"
    assert r["gap_min_us"] == "1750"
    assert r["exposure_us"] == "12462|12212|12212"
    assert r["exposure_log2"] == "-6|-6|-6"
    assert r["ambient_factor"] == "3.0000"
    assert r["in_safety_2_4"] == "no"
    assert r["pattern"].startswith("0 1750 3500 5250 7000 8750 10500 12250|16000 20000")
    r = rows["multi-4x2"]
    assert r["frames"] == "5" and r["flash_count_max"] == "16"
    assert r["exposure_log2"] == "-6|-7|-7|-7|-7"
    assert r["span_us"] == "70000"
    assert rows["multi-3x4"]["flash_count_max"] == "20"
    assert rows["multi-1x4"]["flash_count_max"] == "12"


@pytest.mark.light
def test_a_pattern_above_the_firmware_limit_needs_the_count_limit() -> None:
    with pytest.raises(ValueError, match="20 flashes"):
        c.fixed("multi-t", "multi", "t", multi.M_3X4, render_and_analyse=multi.render_and_analyse)
    b = c.build_session(multi.MULTI_3X4, "chips", 0.5, "radar", "none", count=2, scale=0.25)
    assert all(len(ctx.frames) == 4 for ctx in b.contexts)


@pytest.mark.light
def test_the_runs() -> None:
    assert "multi" in OPTIONS
    runs = multi.RUNS
    chips = [r for r in runs if r.sets == ("chips",) and r.timings == ("radar",)]
    assert chips and {v.name for v in chips[0].variants} == {v.name for v in multi.VARIANTS}
    mic = [r for r in runs if "mic" in r.timings]
    assert mic and {v.name for v in mic[0].variants} >= {"multi-2x4", multi.BEST.name}
    full = [r for r in runs if "full-driver" in r.sets]
    assert full and full[0].count == 50 and full[0].distances == (0.5, 0.7)
    assert set(full[0].sets) == {"full-wedges", "full-irons", "full-driver"}


@pytest.mark.light
def test_the_variants_share_the_cache_of_the_frames(tmp_path: Path) -> None:
    root = tmp_path / "work" / "multi" / "multi-2x4" / "radar" / "none" / "chips-full" / "0.50m"
    assert multi.cache_dir(root) == tmp_path / "work" / "multi"
    assert opt3.cache_root(multi.cache_dir(root)) == tmp_path / "work" / "multi" / "_frames"
    assert multi.cache_dir(tmp_path / "other") == tmp_path / "other"
    # Frame 0 and frame 1 of multi-1x4 and multi-2x4 have the same keys (one render).
    fs = [
        c.frame_session(c.build_session(v, "chips", 0.5, "radar", "none", count=2), root, 1)
        for v in (multi.MULTI_1X4, multi.MULTI_2X4)
    ]
    for j in (0, 1):
        a, _ = opt3.frame_spec(fs[0], j)
        b, _ = opt3.frame_spec(fs[1], j)
        for k in range(2):
            assert opt3.record_key(fs[0], a.items[k]) == opt3.record_key(fs[1], b.items[k])
    s2, _ = opt3.frame_spec(fs[1], 2)
    assert len(s2.items) == 2
