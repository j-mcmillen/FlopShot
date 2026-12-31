"""The study of the near-symmetries of the dot pattern (issue #305): the wrong turns, the
clusters, the fit with mixed orientations, the check of a shot, and the command."""

from __future__ import annotations

import csv
import math
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from flopshot.analysis import orientation as ori
from flopshot.analysis.flashes import impact_from_microphone
from flopshot.analysis.settings import AnalysisSettings
from flopshot.analysis.types import AnalysisInput
from flopshot.storage.model import AppInfo, ControllerInfo, Labels, ShotRecord
from flopshot.synth.study.marking import symmetry as sy
from flopshot.synth.study.marking import symmetry_cli as cli
from flopshot.synth.study.marking import symmetry_shots as ss


def _turn(t: np.ndarray, margin: float = 0.01, view: int = 0) -> dict:
    ang, lat, lon = sy.turn_angle_axis(t)
    return {
        "pattern": "a1",
        "kind": "ideal",
        "distance_m": 0.5,
        "view": view,
        "angle_deg": ang,
        "axis_lat_deg": lat,
        "axis_lon_deg": lon,
        "score": 0.9,
        "margin": margin,
        "pair_margin": float("nan"),
        "marks": 5,
    }


def test_a_turn_and_its_inverse_are_one_near_symmetry() -> None:
    t = sy.turn_matrix(47.0, 20.0, -130.0)
    np.testing.assert_allclose(sy.turn_angle_axis(t), (47.0, 20.0, -130.0), atol=1e-6)
    near = ori.rotvec_to_matrix(np.radians([2.0, 0.0, 1.0])) @ t
    other = sy.turn_matrix(120.0, -10.0, 40.0)
    turns = [_turn(t), _turn(near.T, -0.02, 1), _turn(other, view=2), _turn(t, view=3)]
    first, second = sy.cluster_rows("a1", turns)
    assert (first["images"], second["images"]) == (3, 1)
    assert first["images_wrong_wins"] == 1
    assert first["angle_deg"] == pytest.approx(47.0, abs=2.0)
    assert second["angle_deg"] == pytest.approx(120.0, abs=0.1)


def test_the_dots_that_are_not_painted() -> None:
    a1 = sy.dotset("a1")
    less = sy.dotset("a1-minus:1,24")
    assert less.directions_ball == a1.directions_ball[1:23]
    with pytest.raises(ValueError, match="1 to 24"):
        sy.dotset("a1-minus:25")


def test_the_search_finds_the_symmetry_of_a_symmetric_pattern() -> None:
    """The control of the method: a pattern with an exact symmetry (each dot also at a half turn
    about Z) has a wrong orientation at 180 degrees with the score of the true one, and ``a1``
    has a clear margin at the same view."""
    a1 = sy.dotset("a1")
    d = a1.directions()[:12]
    twice = np.vstack([d, d * [-1.0, -1.0, 1.0]])
    same = type(a1)("twice", tuple(map(tuple, twice)), a1.radii_m[:12] * 2)
    margins = {}
    for ds in (same, a1):
        v = sy.views(ds, "ideal", 0.7, 3, 40, 305)[0]
        lv = ori.Levels(sy.pixels(v, 0.7), sy.mark_pattern(ds))
        true = sy.true_result(lv, v.R_unit_ball)
        assert true is not None
        assert ori.angle_deg(true.R_unit_ball, v.R_unit_ball) < 0.5
        r, s = sy.wrong_orientations(lv, v.R_unit_ball)[0]
        margins[ds.name] = true.score - s
        if ds is same:
            ang, lat, _ = sy.turn_angle_axis(v.R_unit_ball.T @ r)
            assert ang == pytest.approx(180.0, abs=1.0) and abs(lat) == pytest.approx(90.0, abs=1.0)
    assert abs(margins["twice"]) < 0.01
    assert margins["a1"] > 0.15


def test_the_check_finds_a_wrong_turn_of_all_images() -> None:
    """Two images of one ball with the same wrong turn: the search on the common pixels gives the
    inverse of that turn; with the right orientations it changes nothing."""
    ds = sy.dotset("a1")
    pat = sy.mark_pattern(ds)
    vs = sy.views(ds, "ideal", 0.5, 2, 40, 305)
    assert len(vs) == 2
    items = [(sy.pixels(v, 0.5), v.R_unit_ball) for v in vs]
    good = ss.check_shot(items, pat)
    assert not good.changes and good.score > 0.98
    turn = sy.turn_matrix(68.0, 30.0, 10.0)
    bad = ss.check_shot([(p, r @ turn) for p, r in items], pat)
    assert bad.changes and bad.best > bad.score + 0.1
    assert ori.angle_deg(turn @ bad.T, np.eye(3)) < 1.0


def test_the_fit_and_a_part_of_wrong_images() -> None:
    """All images with the same turn: the spin is right. One wrong image of 16: the fit removes
    it. The last half of the flashes wrong: the fit gives a wrong spin or none."""

    def one(part: str) -> dict:
        return ss.run_mix_one((part, 8, 47.0, 4500.0, 0, 305))

    everything = one("all")
    assert everything["outcome"] == "right" and everything["turned_used"] == 16
    single = one("one image")
    assert single["outcome"] == "right" and single["turned_used"] == 0
    assert one("the last half of the flashes")["outcome"] != "right"


@pytest.mark.parametrize("shift", (-1, 0, 1))
def test_the_comparison_finds_a_shifted_flash_number(shift: int) -> None:
    """The comparison with the truth, with right orientations and an injected shift of the flash
    numbers. It does not use the associate step: it fails when the comparison does not tell the
    shift, or when it calls the right orientations wrong."""
    turn = 34.0
    truth_r = [ori.rotvec_to_matrix(np.radians([0.0, turn * k, 0.0])) for k in range(6)]
    # The ball moves 90 px in one flash time. Flash 0 is at rest; camera b does not see flash 4.
    circles = {
        cam: [None if (cam, k) == ("b", 4) else (100.0 + 90.0 * k, y) for k in range(6)]
        for cam, y in (("a", 300.0), ("b", 420.0))
    }

    def camera(c: tuple[float, float] | None) -> dict:
        return {} if c is None else {"x": c[0], "y": c[1]}

    truth = {
        "flashes": [
            {"flash": k, "at_rest": k == 0, "cameras": {c: camera(circles[c][k]) for c in circles}}
            for k in range(6)
        ],
        "objects": {
            "marked_ball": {
                "flashes": [{"flash": k, "R_unit_ball": r.tolist()} for k, r in enumerate(truth_r)]
            }
        },
    }
    images = [
        (cam, k + shift, SimpleNamespace(x=c[k][0] + 0.2, y=c[k][1] - 0.1), truth_r[k])
        for cam, c in circles.items()
        for k in (2, 3, 4)
        if c[k] is not None
    ]
    rows = ss.compare_images(truth, images)
    assert len(rows) == 5
    assert ss.shift_text(rows) == f"{shift:+d}:5"
    for row in rows:
        assert row["flash_given"] - row["flash_true"] == shift
        assert row["err_true_deg"] == pytest.approx(0.0, abs=0.01)
        assert row["err_given_deg"] == pytest.approx(abs(shift) * turn, abs=0.01)


def test_the_known_case_is_a_shifted_flash_number(tmp_path: Path) -> None:
    """The case of the review of pull request #303 (``full-irons``): the error of 67 to 69
    degrees is the turn of the ball in one flash time. One picture with all the flashes does
    not show the flash numbers: each image can get the number of the flash before or after the true
    one. Against its true flash each orientation is right."""
    argv = ["known", "--size", "test", "--out", str(tmp_path / "out")]
    assert cli.main([*argv, "--render", str(tmp_path / "render")], say=lambda t: None) == 0
    with (tmp_path / "out" / "known_images.csv").open(encoding="utf-8") as f:
        rows = [r for r in csv.DictReader(f) if r["err_given_deg"]]
    with (tmp_path / "out" / "known_shots.csv").open(encoding="utf-8") as f:
        (shot,) = csv.DictReader(f)
    assert len(rows) >= 3
    turn = float(shot["turn_per_flash_deg"])
    assert turn == pytest.approx(6500.0 * 6.0 * 1750e-6, abs=0.01)
    assert all(float(r["err_true_deg"]) < 5.0 for r in rows)
    for r in rows:
        shift = int(r["flash_given"]) - int(r["flash_true"])
        assert shift in (-1, 0, 1)
        assert float(r["err_given_deg"]) == pytest.approx(abs(shift) * turn, abs=5.0)
        # The impact time of the microphone removes the shift.
        assert float(r["err_mic_deg"]) < 5.0
    # The flash numbers are not certain: the flight fit gives no launch time then (issue #627). The
    # ball speed does not depend on them.
    shifted = any(r["flash_given"] != r["flash_true"] for r in rows)
    assert shot["launch_err_us"] == "" if shifted else abs(float(shot["launch_err_us"])) < 50.0
    assert float(shot["mic_launch_err_us"]) == pytest.approx(0.0, abs=50.0)
    assert abs(float(shot["ball_speed_err_mps"])) < 0.1
    # The part ``delay`` on the same record: the exact sound delay gives the right numbers.
    argv = ["--size", "test", "--out", str(tmp_path / "out")]
    delay = ["delay", *argv, "--sessions", str(tmp_path / "render")]
    assert cli.main(delay, say=lambda t: None) == 0
    with (tmp_path / "out" / "delay_shots.csv").open(encoding="utf-8") as f:
        errors = {r["error_us"]: r for r in csv.DictReader(f)}
    assert list(errors) == ["none", "0", "-1000"]
    assert errors["none"]["flash_shift"] == shot["flash_shift"]
    assert errors["0"]["flash_shift"].startswith("+0:")
    assert cli.main(["tables", *argv], say=lambda t: None) == 0
    text = (tmp_path / "out" / "symmetry.md").read_text(encoding="utf-8")
    assert "### The sound delay of the microphone with an error" in text
    assert "The errors of the other values of these shots" in text


def test_the_forced_second_anchor_is_in_the_region_of_its_search() -> None:
    """The analysis cannot give an orientation far from the region of the search, thus the
    study does not give one."""
    ds = sy.dotset("a1")
    v = sy.views(ds, "real", 0.5, 3, 40, 305)[0]
    lv = ori.Levels(sy.pixels(v, 0.5), sy.mark_pattern(ds))
    around = sy.turn_matrix(10.0, 0.0, 0.0) @ v.R_unit_ball
    found = sy.wrong_orientations(lv, v.R_unit_ball, around=around, within_deg=45.0)
    assert found
    for r, _ in found:
        assert ori.angle_deg(r, around) <= 45.0 + sy.REGION_MOVE_DEG
        assert ori.angle_deg(r, v.R_unit_ball) > sy.TRUE_DEG


@pytest.mark.parametrize("delay_us", [1471.0, 2099.0, 2915.0])
def test_each_error_of_the_delay_keeps_the_microphone_hint(delay_us: float) -> None:
    """The true delay of the spin sets is 1471 us at the least (0.5 m), less than the largest
    error of the study. Each row with an error must have an impact time, and the impact time must
    have that error (a delay that is too long gives an impact time that is too early)."""
    impact_us = 1_000_000.0
    mic = {"mic_us": impact_us + delay_us}
    record = ShotRecord(
        number=1,
        session_id="s",
        created_utc="2026-12-26T00:00:00.000Z",
        app=AppInfo("test"),
        controller=ControllerInfo(None, None, None, None),
        trigger="radar",
        clock=None,
        controller_record=mic,
        cameras={},
    )
    inp = AnalysisInput(record, None, Labels(), settings=AnalysisSettings())
    assert min(e for e in ss.DELAY_ERRORS_US if e is not None) == -1500.0
    for error in ss.DELAY_ERRORS_US:
        row = ss.with_delay_error(inp, delay_us, error)
        assert row.settings.mic_hint is True
        got = impact_from_microphone(row.record, row.sound_delay_us)
        if error is None:
            assert got is None
        else:
            assert got == pytest.approx(impact_us - error)
    assert inp.record.controller_record == {"mic_us": impact_us + delay_us}


def test_the_delay_table_counts_the_shifted_shots() -> None:
    def row(record: int, error: object, shift: str, a: str, result: str = "ok") -> dict:
        return {
            "profile": "measured",
            "set": "spin-placed",
            "distance_m": 0.5 if record == 1 else 0.7,
            "record": record,
            "true_delay_us": 2915.0,
            "error_us": error,
            "result": result,
            "flash_shift": shift,
            "launch_err_us": 0.0,
            "orient_err_a_deg": a,
            "orient_err_b_deg": 2.0,
        }

    rows = [
        row(1, "none", "-1:2", "33.10 33.90"),
        row(2, "none", "+0:2", "1.00 2.00", "partial"),
        row(1, 0.0, "+0:2", "1.10 1.90"),
        row(2, 0.0, "+0:2", "1.00 2.00"),
    ]
    none, exact = [x for x in cli.delay_table(rows) if x.startswith(("| no delay", "| 0 "))]
    # Shifted, with orientations, ok, partial, another result, shifted with ok and no reason.
    assert none.startswith("| no delay | - | 1 | 1 | 1 | 1 | 0 | 1 |") and none.endswith("fail |")
    assert exact.startswith("| 0 | 0 | 0 | 0 | 2 | 0 | 0 | 0 |") and exact.endswith("pass |")


def test_the_parts_and_the_tables(tmp_path: Path) -> None:
    """The small run of the views, the fit and the spin step, and ``symmetry.md``."""
    argv = ["--size", "test", "--out", str(tmp_path)]
    for part in ("turns", "mix", "tracker", "anchors", "tables"):
        assert cli.main([part, *argv], say=lambda t: None) == 0
    text = (tmp_path / "symmetry.md").read_text(encoding="utf-8")
    for title in (
        "The margin against",
        "The fit of the spin",
        "The real spin step",
        "The search of an anchor",
    ):
        assert f"### {title}" in text
    with (tmp_path / "tracker.csv").open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == len(ss.FAMILIES) * len(sy.KINDS) * len(ss.MODES)
    assert all(r["outcome"] != "wrong" for r in rows)
    with (tmp_path / "views.csv").open(encoding="utf-8") as f:
        views = list(csv.DictReader(f))
    assert views and all(math.isfinite(float(r["margin"])) for r in views)


@pytest.mark.parametrize("part", cli.SESSION_PARTS)
def test_a_part_with_records_needs_the_sessions(part: str, tmp_path: Path) -> None:
    with pytest.raises(SystemExit):
        cli.main([part, "--out", str(tmp_path)], say=lambda t: None)
