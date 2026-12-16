"""Tests of option 3 of the flash pattern study (two frames for each shot; issues #98, #286 and
#42; ``flopshot.synth.study.flashpattern.opt3``). No test renders a set: the tests are in the
tier "Light"."""

from __future__ import annotations

import math
from pathlib import Path

import pytest
from test_storage_factory import shot_record

from flopshot.analysis.associate import record_flashes
from flopshot.synth.study.flashpattern import common as c
from flopshot.synth.study.flashpattern import opt3


@pytest.mark.light
def test_two_gives_the_offsets_from_the_first_flash_of_the_shot() -> None:
    assert opt3.two((0, 4000), (0, 4000, 8000), 20_000) == ((0, 4000), (20_000, 24_000, 28_000))


@pytest.mark.light
def test_the_variants_obey_the_limits_of_the_contract() -> None:
    assert opt3.VARIANTS
    names = [v.name for v in opt3.VARIANTS]
    assert len(names) == len(set(names))
    for v in opt3.VARIANTS:
        assert v.option == "opt3" and v.name.startswith("opt3-")
        pats = [*v.all_patterns, *v.fallbacks.values()]
        for p in pats:
            assert c.pattern_problems(p) == []
            assert c.flash_count(p) <= 16
            if len(p) > 1:
                assert v.render_and_analyse is opt3.render_and_analyse
                # Each frame exposure (one log2 step) ends before the next camera trigger.
                for k in range(len(p) - 1):
                    step = 2.0 ** c.frame_exposure(p, k)[1] * 1e6
                    assert p[k][0] + step <= p[k + 1][0]
        if v.uses_radar:
            assert len(v.steps) <= 4 and math.isinf(v.steps[-1][0])
            # The fast step of a hybrid is the pattern of today (one frame).
            assert v.steps[-1][1] == c.TODAY
            assert "fixed-unequal" in v.fallbacks


@pytest.mark.light
def test_the_runs_cover_the_matrix_of_the_brief() -> None:
    runs = opt3.RUNS
    timings = {t for r in runs for t in r.timings}
    assert timings == {"radar", "mic", "mic-late"}
    cases = {rc for r in runs for rc in r.radar_cases}
    assert {"exact", "err10", "err20"} <= cases
    # absent-today and absent-fixed-unequal are not run (the reference row and option 2 give
    # them, see report.md).
    assert "absent-today" not in cases and "absent-fixed-unequal" not in cases
    control = [r for r in runs if "full-wedges" in r.sets]
    assert control and all(
        r.count == 10 and r.sets == ("full-wedges", "full-driver") for r in control
    )


@pytest.mark.light
def test_the_noise_seed_of_each_frame() -> None:
    assert opt3.frame_seed(None, 1) is None
    assert opt3.frame_seed(123, 0) == 123
    s1 = opt3.frame_seed(123, 1)
    assert s1 is not None and s1 != 123
    assert opt3.frame_seed(123, 1) == s1  # the same each time
    assert opt3.frame_seed(124, 1) != s1


@pytest.mark.light
def test_frame_spec_gives_one_session_for_each_frame() -> None:
    pattern = opt3.two((0, 4000), (0, 4000, 8000), 20_000)
    v = c.fixed("opt3-t", "opt3", "t", pattern, render_and_analyse=opt3.render_and_analyse)
    b = c.build_session(v, "chips", 0.5, "radar", "none", count=3, scale=0.25)
    fs = c.frame_session(b, Path("unused"), 1)
    s0, where0 = opt3.frame_spec(fs, 0)
    s1, where1 = opt3.frame_spec(fs, 1)
    assert where0 == where1 == (0, 1, 2)
    for k, shot in enumerate(fs.shots):
        assert s0.items[k].pattern == shot.flashes[0]
        assert s0.items[k].seed == shot.noise_seed
        p1 = s1.items[k].pattern
        assert p1.frame == 0  # the generator makes frame 0 only
        assert p1.first_us == shot.flashes[1].first_us == shot.context.first_us + 20_000
        assert p1.offsets() == (0, 4000, 8000)
        assert s1.items[k].seed == opt3.frame_seed(shot.noise_seed, 1)
        assert s1.items[k].shot is shot.record.shot  # the same shot
    assert s0.name != s1.name and s0.rig is s1.rig and s0.geometry is s1.geometry


@pytest.mark.light
def test_frame_spec_leaves_out_the_shots_without_the_frame() -> None:
    v = c.step_table(
        "opt3-t",
        "opt3",
        "t",
        [(15.0, opt3.two((0, 4000), (0, 4000), 20_000)), (math.inf, c.TODAY)],
        render_and_analyse=opt3.render_and_analyse,
        fallbacks={"fixed-unequal": c.TODAY},
    )
    b = c.build_session(v, "chips", 0.5, "radar", "exact", count=3, scale=0.25)
    fs = c.frame_session(b, Path("unused"), 1)
    n_two = sum(len(s.flashes) == 2 for s in fs.shots)
    assert 0 < n_two < len(fs.shots)
    s1, where1 = opt3.frame_spec(fs, 1)
    assert len(s1.items) == len(where1) == n_two
    assert all(len(fs.shots[k].flashes) == 2 for k in where1)


@pytest.mark.light
def test_join_frames_gives_a_record_of_two_frames_that_the_analysis_reads() -> None:
    r0 = shot_record(1)
    r1 = shot_record(1)
    r0.controller_record = {"camera_us": 100, "flash_us": [1000, 5000]}
    r1.controller_record = {"camera_us": 20_100, "flash_us": [21_000, 25_000]}
    for cam in "ab":
        r0.cameras[cam].frames[0].flash_us = [1000, 5000]
        r1.cameras[cam].frames[0].flash_us = [21_000, 25_000]
    j = opt3.join_frames(r0, [r1])
    for cam in "ab":
        f0, f1 = j.cameras[cam].frames
        assert (f0.frame, f1.frame) == (0, 1)
        assert f1.image is r1.cameras[cam].frames[0].image and f1.file is None
        assert f1.flash_us == [21_000, 25_000]
    assert j.controller_record["camera_trigger_us"] == [100, 20_100]
    assert j.controller_record["frame_flash_us"] == [[1000, 5000], [21_000, 25_000]]
    # The record of frame 0 does not change.
    assert len(r0.cameras["a"].frames) == 1 and "frame_flash_us" not in r0.controller_record
    flashes = record_flashes(j)
    assert [(f.frame, f.flash, f.start_us) for f in flashes] == [
        (0, 0, 1000),
        (0, 1, 5000),
        (1, 0, 21_000),
        (1, 1, 25_000),
    ]


@pytest.mark.light
def test_the_cache_of_the_frames_is_shared_by_the_variants(tmp_path: Path) -> None:
    root = tmp_path / "work" / "opt3" / "opt3-x" / "radar" / "none" / "chips-full" / "0.50m"
    assert opt3.cache_root(root) == tmp_path / "work" / "opt3" / "_frames"
    assert opt3.cache_root(tmp_path / "other") == tmp_path / "other" / "_frames"
    # Frame 0 of the two-frame pattern and the one-frame pattern with the same flashes have the
    # same key (the same render); frame 1 has another key.
    two = c.fixed("opt3-a", "opt3", "a", opt3.ALWAYS_16, render_and_analyse=opt3.render_and_analyse)
    one = c.fixed("opt3-b", "opt3", "b", (opt3.FRAME,), render_and_analyse=opt3.render_and_analyse)
    fs2 = c.frame_session(c.build_session(two, "chips", 0.5, "radar", "none", count=2), root, 1)
    fs1 = c.frame_session(c.build_session(one, "chips", 0.5, "radar", "none", count=2), root, 1)
    s20, _ = opt3.frame_spec(fs2, 0)
    s21, _ = opt3.frame_spec(fs2, 1)
    s10, _ = opt3.frame_spec(fs1, 0)
    for k in range(2):
        key = opt3.record_key(fs2, s20.items[k])
        assert key == opt3.record_key(fs1, s10.items[k])
        assert key != opt3.record_key(fs2, s21.items[k])
