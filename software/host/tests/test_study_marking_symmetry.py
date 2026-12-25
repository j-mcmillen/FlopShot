"""The study of the near-symmetries of the dot pattern (issue #305): the wrong turns, the
clusters, the fit with mixed orientations, the check of a shot, and the command."""

from __future__ import annotations

import csv
import math
from pathlib import Path

import numpy as np
import pytest

from flopshot.analysis import orientation as ori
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


def test_the_known_case_is_a_shifted_flash_number(tmp_path: Path) -> None:
    """The case of the review of pull request #303 (``full-irons``): the error of 67 to 69
    degrees is the turn of the ball in one flash time. The associate step gives each image the
    number of the flash before the true one; against its true flash each orientation is right."""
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
        # 0 when a later associate step gives the true number.
        assert shift in (-1, 0)
        assert float(r["err_given_deg"]) == pytest.approx(abs(shift) * turn, abs=5.0)
        # The impact time of the microphone removes the shift.
        assert float(r["err_mic_deg"]) < 5.0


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


def test_the_records_part_needs_the_sessions(tmp_path: Path) -> None:
    with pytest.raises(SystemExit):
        cli.main(["records", "--out", str(tmp_path)], say=lambda t: None)
