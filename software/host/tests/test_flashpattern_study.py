"""Tests of the common code of the flash pattern study (issues #98 and #286;
``flopshot.synth.study.flashpattern.common``; contract
``software/docs/vision-flash-pattern-study/contract.md``).

The tests marked ``light`` render no image. One test renders 2 small shots (320 x 200)."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pytest

import flopshot.synth.study.flashpattern as package
from flopshot.benchmark import vision4
from flopshot.benchmark.compare import RecordOutcome
from flopshot.synth.sets import plan as plans
from flopshot.synth.sets.build import session_seed, session_spec
from flopshot.synth.study.flashpattern import __main__ as command
from flopshot.synth.study.flashpattern import common as c
from flopshot.synth.study.flashpattern.reference import REFERENCE, RUNS


@pytest.mark.light
def test_radar_start_with_the_reference_gives_the_flash_times_of_the_profile_measured() -> None:
    # Contract section 2: with the reference pattern, the case radar gives exactly the pattern
    # of the profile measured for the chips set (all 100 shots, scale has no effect on it).
    sp = plans.plan_set("chips", "full")[0]
    seed = session_seed("chips", "measured", 0.5, 0)
    base = session_spec("chips", sp, profile="measured", distance_m=0.5, scale=0.25, seed=seed)
    built = c.build_session(REFERENCE, "chips", 0.5, "radar", "none", scale=0.25)
    assert len(built.spec.items) == 100
    assert built.spec.seed == base.seed == seed
    for a, b in zip(base.items, built.spec.items, strict=True):
        assert b.pattern.flash_us() == a.pattern.flash_us()
        assert b.pattern.width_us == a.pattern.width_us == 12
        assert b.shot == a.shot
    # 2 flashes before the impact, the first flash after it 100 us to 1650 us after it.
    for ctx in built.contexts:
        t = [ctx.first_us + v + 6.0 for v in ctx.frames[0]]
        after = [x - ctx.impact_us for x in t if x > ctx.impact_us]
        assert len(after) == 6
        assert 99.5 <= after[0] <= 1650.5


@pytest.mark.light
def test_the_timing_cases() -> None:
    assert c.first_flash_us("mic", 1_000_000.0, 0.3) == 1_003_200
    assert c.first_flash_us("mic-late", 1_000_000.0, 0.3) == 1_008_000
    assert c.first_flash_us("mic", 1_000_000.0, 0.3, extra_delay_us=500) == 1_003_700
    # Radar: the image time of the first flash is 3400 - phase * 1550 before the impact.
    for phase in (0.0, 0.5, 1.0):
        start = c.first_flash_us("radar", 1_000_000.0, phase)
        lead = 3400.0 - phase * 1550.0
        assert abs((1_000_000.0 - (start + 6.0)) - lead) <= 0.5
    with pytest.raises(ValueError):
        c.first_flash_us("none", 0.0, 0.0)


@pytest.mark.light
def test_the_radar_speed_model() -> None:
    u = float(np.random.default_rng([72101, 286, 7]).uniform())
    assert c.radar_error("chips", 7, "exact") == 0.0
    assert c.radar_error("chips", 7, "err10") == pytest.approx(0.10 * (2 * u - 1))
    assert c.radar_error("chips", 7, "err20") == pytest.approx(0.20 * (2 * u - 1))
    assert c.club_speed_seen("chips", 7, "err20", 10.0) == pytest.approx(
        10.0 * (1 + 0.2 * (2 * u - 1))
    )
    assert c.club_speed_seen("chips", 7, "absent-today", 10.0) is None
    assert c.club_speed_seen("chips", 7, "none", 10.0) is None
    errors = [c.radar_error("chips", k, "err10") for k in range(100)]
    assert all(-0.1 <= e <= 0.1 for e in errors)
    assert len(set(errors)) == 100


@pytest.mark.light
def test_the_radar_cases_of_a_variant() -> None:
    table = c.step_table("opt1-t", "opt1", "x", [(12.0, c.equal(4, 4000)), (math.inf, c.TODAY)])
    cases = ("exact", "err10", "absent-today", "absent-slowest")
    assert c.radar_cases_of(REFERENCE, "radar", cases) == ("none",)
    assert c.radar_cases_of(table, "radar", cases) == cases
    assert c.radar_cases_of(table, "mic", cases) == ("absent-today", "absent-slowest")
    with pytest.raises(ValueError):
        c.radar_cases_of(table, "radar", ("exactly",))
    assert c.shot_frames(table, "exact", 11.9) == c.equal(4, 4000)
    assert c.shot_frames(table, "exact", 12.0) == c.TODAY
    assert c.shot_frames(table, "absent-today", None) == c.TODAY
    assert c.shot_frames(table, "absent-slowest", None) == c.equal(4, 4000)
    with pytest.raises(ValueError, match="fixed-unequal"):
        c.shot_frames(table, "absent-fixed-unequal", None)
    unequal = ((0, 3000, 5500, 7500, 9000),)
    t2 = c.step_table(
        "opt1-t2",
        "opt1",
        "x",
        [(12.0, c.equal(4, 4000)), (math.inf, c.TODAY)],
        fallbacks={"fixed-unequal": unequal},
    )
    assert c.shot_frames(t2, "absent-fixed-unequal", None) == unequal


@pytest.mark.light
def test_a_step_table() -> None:
    v = c.step_table(
        "opt1-table2", "opt1", "d", [(8.0, ((0, 6000, 12000),)), (math.inf, c.equal(3, 1750))]
    )
    assert v.pattern_text() == "8.0:0 6000 12000;inf:0 1750 3500"
    assert v.uses_radar
    assert v.select(None) == c.TODAY
    assert len(v.all_patterns) == 2
    with pytest.raises(ValueError, match="inf"):
        c.step_table("opt1-x", "opt1", "d", [(8.0, c.TODAY)])
    with pytest.raises(ValueError, match="4 steps"):
        c.step_table(
            "opt1-x", "opt1", "d", [(float(k), c.TODAY) for k in range(4)] + [(math.inf, c.TODAY)]
        )
    with pytest.raises(ValueError, match="start with"):
        c.fixed("x", "opt1", "d", c.TODAY)


@pytest.mark.light
def test_the_limits_of_a_pattern() -> None:
    assert c.pattern_problems(c.TODAY) == []
    assert c.pattern_problems(c.equal(16, 412)) == []
    assert any("17 flashes" in p for p in c.pattern_problems(c.equal(17, 1000)))
    assert any("gap of 399" in p for p in c.pattern_problems(c.equal(2, 411)))
    assert any("500000" in p for p in c.pattern_problems(((0, 499_990),)))
    assert any("first offset" in p for p in c.pattern_problems(((5, 2000),)))
    # Two frames: the exposure of frame 0 (12462 us, step 2^-6 s = 15625 us) must end before
    # the trigger of frame 1 (200 us before its first flash).
    assert (
        c.pattern_problems(((0, 1750, 3500, 5250, 7000, 8750, 10500, 12250), (20_000, 21_750)))
        == []
    )
    bad = c.pattern_problems(((0, 1750, 3500, 5250, 7000, 8750, 10500, 12250), (15_000, 16_750)))
    assert any("frame 0" in p for p in bad)
    with pytest.raises(ValueError, match="render_and_analyse"):
        c.fixed("opt3-x", "opt3", "d", ((0, 2000), (20_000, 22_000)))


@pytest.mark.light
def test_exposure_and_safety_range() -> None:
    assert c.exposure(c.TODAY) == ((12462,), (-6,), 1.0)
    assert c.in_safety_2_4(c.TODAY)
    assert not c.in_safety_2_4(c.equal(9, 1750))
    assert not c.in_safety_2_4(c.equal(8, 1499))
    two = ((0, 4000, 8000), (20_000, 24_000))
    us, lg, amb = c.exposure(two)
    assert us == (8212, 4212)
    assert lg == (-6, -7)
    assert amb == pytest.approx((15625 + 7812.5) / 15625)
    assert c.gap_min_us(two) == 4000
    assert c.span_us(two) == 24_000
    assert c.flash_count(two) == 5
    assert c.frames_text(two) == "0 4000 8000|20000 24000"
    cols = c.pattern_columns([c.TODAY, c.equal(4, 6000)])
    assert cols["exposure_us"] == "18212"
    assert cols["exposure_log2"] == "-5"
    assert cols["ambient_factor"] == "2.0000"
    assert cols["flash_count_max"] == "8"
    assert cols["gap_min_us"] == "1750"
    assert cols["span_us"] == "18000"
    assert cols["in_safety_2_4"] == "yes"


@pytest.mark.light
def test_step_and_turn_use_the_intervals_after_the_impact() -> None:
    frames = ((0, 1000, 3000, 7000),)
    # Image times 6, 1006, 3006, 7006 from first_us = 0; impact at 500: intervals 2000, 4000.
    assert c.moving_intervals(frames, 0, 500.0) == [2000, 4000]
    assert c.moving_intervals(frames, 0, 8000.0) == []
    assert c.step_d(0.04267, 1e6) == pytest.approx(1.0)
    assert c.turn_deg(60.0, 1e6) == pytest.approx(360.0)
    # 3000 rpm: a half turn in 10 000 us.
    assert c.turn_deg(3000.0, 10_000) == pytest.approx(180.0)


@pytest.mark.light
def test_lowest_speed_95_and_bands() -> None:
    assert c.lowest_speed_95([]) is None
    assert c.lowest_speed_95([(5.0, False), (6.0, True), (7.0, True)]) == 6.0
    assert c.lowest_speed_95([(5.0, False)]) is None
    # 20 shots: 1 failure of 20 is 95 %.
    rows = [(float(k), k != 10) for k in range(20)]
    assert c.lowest_speed_95(rows) == 0.0
    rows = [(float(k), k not in (3, 10)) for k in range(20)]
    # 16 shots from 4 m/s with 1 failure is less than 95 %: the first S is above the failure.
    assert c.lowest_speed_95(rows) == 11.0
    assert c.in_band(5.0, 5, 9) and not c.in_band(9.0, 5, 9) and c.in_band(33.0, 29, 33)
    assert [c.band_name(*b) for b in c.BANDS][0] == "band_5_9"


def _shot(
    record: int, speed: float, errors: tuple[float, float, float], status: str, two: bool
) -> vision4.Shot:
    vals = {
        k: vision4.Value(
            truth=speed if k == "ball_speed_mps" else 1.0, value=1.0, status=status, error=e
        )
        for k, e in zip(c.KEYS, errors, strict=True)
    }
    return vision4.Shot(
        profile="measured",
        distance_m=0.5,
        set_name="chips",
        session="s",
        record=record,
        club="",
        seed=0,
        tee_x_m=None,
        tee_y_m=None,
        cameras="a+b" if two else "a",
        two_cameras=two,
        result="",
        flags="",
        causes="",
        analysis_error="",
        values=vals,
        reasons="",
    )


def _ctx(index: int, speed: float, timing: str = "radar") -> c.ShotContext:
    return c.ShotContext(
        index=index,
        set_name="chips",
        distance_m=0.5,
        timing=timing,
        radar_case="none",
        club_speed_seen_mps=None,
        ball_speed_mps=speed,
        club_speed_mps=speed / 1.1,
        spin_rate_rpm=200.0 * speed,
        phase=0.5,
        impact_us=10_000.0,
        first_us=10_000 - 2_631,
        frames=c.TODAY,
    )


@pytest.mark.light
def test_strict_and_loose_pass() -> None:
    good = _shot(1, 10.0, (0.5, 0.2, -0.3), "measured", True)
    assert c.strict_pass(good) and c.loose_pass(good)
    est = _shot(1, 10.0, (0.5, 0.2, -0.3), "estimated", True)
    assert not c.strict_pass(est) and c.loose_pass(est)
    one = _shot(1, 10.0, (0.5, 0.2, -0.3), "measured", False)
    assert not c.strict_pass(one) and c.loose_pass(one)
    out = _shot(1, 10.0, (1.0, 0.2, -0.3), "measured", True)
    assert not c.strict_pass(out) and not c.loose_pass(out)
    assert not c.strict_pass(None) and not c.loose_pass(None)


@pytest.mark.light
def test_summary_row() -> None:
    rows = [
        c.ShotResult("reference", _ctx(0, 6.0), "full", _shot(1, 6.0, (2, 0, 0), "measured", True)),
        c.ShotResult(
            "reference", _ctx(1, 10.0), "full", _shot(2, 10.0, (0, 0, 0), "measured", True)
        ),
        c.ShotResult(
            "reference", _ctx(2, 30.0), "full", _shot(3, 30.0, (0, 0, 0), "estimated", True)
        ),
        c.ShotResult("reference", _ctx(3, 31.0), "full", None),
    ]
    r = c.summary_row(rows)
    assert r["shots"] == "4"
    assert r["strict_pass"] == "1" and r["loose_pass"] == "2"
    assert r["strict_share"] == "0.2500" and r["loose_share"] == "0.5000"
    assert r["lowest_speed_95_mps"] == ""
    assert r["slowest_pass_mps"] == "10"
    assert r["band_5_9"] == "0.0000" and r["band_9_13"] == "1.0000" and r["band_13_17"] == ""
    assert r["band_29_33"] == "0.0000"
    assert r["step_d_min"] == f"{6.0 * 1750e-6 / 0.04267:.4g}"
    # 31 m/s x 200 rpm per m/s = 6200 rpm: 65.1 degrees in 1750 us; no half turn.
    assert r["half_turn_share_any"] == "0.0000"
    assert r["exposure_us"] == "12462" and r["in_safety_2_4"] == "yes"
    row = c.shot_row(rows[3])
    assert row["analysis_error"] == "no record" and row["strict_pass"] == "no"
    assert list(row) == list(c.SHOT_COLUMNS)


@pytest.mark.light
def test_tables_merge_and_are_the_same_for_the_same_inputs(tmp_path: Path) -> None:
    other = c.fixed("reference-b", "reference", "B", c.equal(4, 3000))

    def rows(variant: str, timing: str, speed: float) -> list[c.ShotResult]:
        return [
            c.ShotResult(
                variant,
                _ctx(0, speed, timing),
                "full",
                _shot(1, speed, (0, 0, 0), "measured", True),
            )
        ]

    a = rows("reference", "radar", 10.0) + rows("reference", "mic", 10.0)
    c.merge_tables(
        tmp_path,
        [REFERENCE],
        [c.shot_row(r) for r in a],
        [c.summary_row(a[:1]), c.summary_row(a[1:])],
    )
    first = {n: (tmp_path / n).read_bytes() for n in (c.VARIANTS_CSV, c.SHOTS_CSV, c.SUMMARY_CSV)}
    b = rows("reference-b", "radar", 12.0)
    c.merge_tables(tmp_path, [other], [c.shot_row(r) for r in b], [c.summary_row(b)])
    summary = c.read_csv(tmp_path / c.SUMMARY_CSV)
    assert [(r["variant"], r["timing"]) for r in summary] == [
        ("reference", "radar"),
        ("reference", "mic"),
        ("reference-b", "radar"),
    ]
    assert len(c.read_csv(tmp_path / c.SHOTS_CSV)) == 3
    assert [r["variant"] for r in c.read_csv(tmp_path / c.VARIANTS_CSV)] == [
        "reference",
        "reference-b",
    ]
    # A new run of the first variant replaces its rows; the same inputs give the same bytes.
    (tmp_path / c.VARIANTS_CSV).unlink()
    (tmp_path / c.SHOTS_CSV).unlink()
    (tmp_path / c.SUMMARY_CSV).unlink()
    c.merge_tables(
        tmp_path,
        [REFERENCE],
        [c.shot_row(r) for r in a],
        [c.summary_row(a[:1]), c.summary_row(a[1:])],
    )
    c.merge_tables(
        tmp_path,
        [REFERENCE],
        [c.shot_row(r) for r in a],
        [c.summary_row(a[:1]), c.summary_row(a[1:])],
    )
    for n, data in first.items():
        assert (tmp_path / n).read_bytes() == data
    text = (tmp_path / c.SUMMARY_CSV).read_text(encoding="utf-8")
    assert "\r" not in text and str(tmp_path) not in text


@pytest.mark.light
def test_the_hook_for_more_than_one_frame_gets_the_frames(tmp_path: Path) -> None:
    seen: list[c.FrameSession] = []

    def hook(fs: c.FrameSession) -> list[RecordOutcome]:
        seen.append(fs)
        out = []
        for k, shot in enumerate(fs.shots):
            truth = {
                "shot": {
                    "ball_speed_mps": shot.plan.ball_speed_mps,
                    "vla_deg": shot.plan.vla_deg,
                    "hla_deg": 0.0,
                },
                "geometry": {"distance_m": fs.distance_m},
            }
            out.append(
                RecordOutcome(
                    "chips",
                    fs.spec.name,
                    "id",
                    k + 1,
                    None,
                    fs.distance_m,
                    truth,
                    None,
                    "no analysis",
                )
            )
        return out

    two = ((0, 4000, 8000), (20_000, 24_000, 28_000))
    v = c.fixed("opt3-test", "opt3", "Two frames.", two, render_and_analyse=hook)
    rows = c.run(
        [v],
        option="opt3",
        out_dir=tmp_path / "out",
        work_dir=tmp_path / "work",
        timings=("mic",),
        sets=("chips",),
        distances=(0.5,),
        workers=1,
        count=2,
        scale=0.25,
    )
    (fs,) = seen
    assert fs.work_dir.is_dir() and fs.work_dir.is_relative_to(tmp_path / "work")
    assert len(fs.shots) == 2
    for shot in fs.shots:
        f0, f1 = shot.flashes
        assert (f0.frame, f1.frame) == (0, 1)
        assert f0.first_us == round(shot.record.shot.impact_us) + 3200 == shot.context.first_us
        assert f1.first_us == f0.first_us + 20_000
        assert f1.offsets() == (0, 4000, 8000)
        assert shot.record.pattern == f0
        assert shot.noise_seed is not None
    assert [r.context.frames for r in rows] == [two, two]
    summary = c.read_csv(tmp_path / "out" / c.SUMMARY_CSV)
    assert summary[0]["exposure_us"] == "8212|8212"
    assert summary[0]["strict_pass"] == "0"
    shots = c.read_csv(tmp_path / "out" / c.SHOTS_CSV)
    assert shots[0]["pattern"] == "0 4000 8000|20000 24000 28000"
    assert shots[0]["analysis_error"] == "no analysis"


def test_a_small_run_renders_analyses_and_uses_the_sessions_again(tmp_path: Path) -> None:
    # 2 chips at 320 x 200 (not the scale of the study): the path of the render and the analysis.
    kw = dict(
        option="reference",
        out_dir=tmp_path / "out",
        work_dir=tmp_path / "work",
        timings=("radar",),
        sets=("chips",),
        distances=(0.5,),
        workers=1,
        count=2,
        scale=0.25,
    )
    rows = c.run([REFERENCE], **kw)  # type: ignore[arg-type]
    assert len(rows) == 2
    assert all(r.shot is not None and r.shot.record == r.context.index + 1 for r in rows)
    assert all(
        r.shot.value("ball_speed_mps").truth == pytest.approx(r.context.ball_speed_mps)
        for r in rows
        if r.shot
    )
    first = (tmp_path / "out" / c.SHOTS_CSV).read_bytes()
    done = list((tmp_path / "work").rglob(c._DONE))
    assert len(done) == 1
    stamp = done[0].stat().st_mtime_ns
    c.run([REFERENCE], **kw)  # type: ignore[arg-type]
    assert done[0].stat().st_mtime_ns == stamp  # the session was used again
    assert (tmp_path / "out" / c.SHOTS_CSV).read_bytes() == first


@pytest.mark.light
def test_the_reference_runs_of_the_contract() -> None:
    chips, control = RUNS
    assert chips.timings == ("radar", "mic", "mic-late") and chips.sets == ("chips",)
    assert control.timings == ("radar",) and control.sets == ("full-wedges", "full-driver")
    assert chips.distances == control.distances == (0.5, 0.7)
    assert c.SET_SIZES == {"chips": "full", "full-wedges": "ci", "full-driver": "ci"}
    assert REFERENCE.all_patterns == (c.TODAY,) and not REFERENCE.uses_radar


@pytest.mark.light
def test_the_command_writes_into_the_folder_of_the_option() -> None:
    assert "flash pattern study" in (package.__doc__ or "")
    out = command.default_out("reference")
    assert out.parts[-3:] == ("docs", "vision-flash-pattern-study", "reference")
    assert (out.parent / "contract.md").is_file()
    with pytest.raises(SystemExit):
        command.main(["opt9", "--work", "x"])
