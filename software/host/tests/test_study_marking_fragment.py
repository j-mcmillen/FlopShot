"""The fragment part of the marking study (issue #102): the measures of the pieces, the real
finders on a small scene, and the columns of the CSV files."""

from __future__ import annotations

import csv
import math

import cv2
import numpy as np
import pytest

from flopshot.synth.render import RenderSettings
from flopshot.synth.study.marking import fragment as F


def _disc(shape: tuple[int, int], cx: float, cy: float, r: float) -> np.ndarray:
    yy, xx = np.mgrid[0 : shape[0], 0 : shape[1]]
    return (xx - cx) ** 2 + (yy - cy) ** 2 <= r * r


def _ring(cx: float, cy: float, r: float, n: int = 360) -> np.ndarray:
    a = np.linspace(0.0, 2.0 * math.pi, n, endpoint=False)
    return np.column_stack([cx + r * np.cos(a), cy + r * np.sin(a)])


def test_a_full_disc_is_one_piece_without_dark_parts() -> None:
    disc = _disc((80, 80), 40, 40, 25)
    m = F.piece_measures(disc.copy(), disc, _ring(40, 40, 23))
    assert m.pieces == 1
    assert m.largest_piece_share == pytest.approx(1.0)
    assert m.dark_share == 0.0
    assert m.outline_dark_share == 0.0
    assert m.inscribed_share == pytest.approx(1.0, abs=0.06)


def test_a_band_through_the_centre_cuts_the_disc_in_two_halves() -> None:
    disc = _disc((80, 80), 40, 40, 25)
    bright = disc.copy()
    bright[:, 38:43] = False  # a dark band of 5 px through the centre
    m = F.piece_measures(bright, disc, _ring(40, 40, 23))
    assert m.pieces == 2
    area = disc.sum()
    band = (disc & ~bright).sum()
    assert m.dark_share == pytest.approx(band / area)
    assert m.largest_piece_share == pytest.approx((area - band) / 2 / area, rel=0.02)
    # The band cuts the outline in 2 places: 2 x 5 px of a circle of 2 pi 23 px.
    assert m.outline_dark_share == pytest.approx(10 / (2 * math.pi * 23), abs=0.01)


def test_a_dot_in_the_centre_makes_the_inscribed_disc_small_without_a_cut() -> None:
    disc = _disc((80, 80), 40, 40, 25)
    bright = disc & ~_disc((80, 80), 40, 40, 4)
    m = F.piece_measures(bright, disc, _ring(40, 40, 23))
    assert m.pieces == 1
    assert m.inscribed_share < 0.6
    assert m.largest_piece_share > 0.95


def test_the_reference_counts_only_the_dark_part_that_the_marks_make() -> None:
    disc = _disc((80, 80), 40, 40, 25)
    plain = disc.copy()
    plain[:, :25] = False  # the side away from the light is dark on the plain ball
    marked = plain.copy()
    marked[38:43, :] = False  # a band
    with_ref = F.piece_measures(marked, disc, _ring(40, 40, 23), plain)
    without = F.piece_measures(marked, disc, _ring(40, 40, 23))
    assert with_ref.dark_share == pytest.approx((plain & ~marked).sum() / disc.sum())
    assert without.dark_share > with_ref.dark_share
    # The lit outline samples: the band cuts the lit part of the outline once.
    assert 0.0 < with_ref.outline_dark_share < without.outline_dark_share
    # Small specks under PIECE_MIN_PX do not count as pieces.
    specks = plain.copy()
    specks[60, 60] = False
    specks[61, 61] = False
    assert F.piece_measures(specks, disc, _ring(40, 40, 23)).pieces == 1


def test_match_finds_the_nearest_result_within_the_limit() -> None:
    class P:
        outline_x_px, outline_y_px, outline_r_px = 100.0, 50.0, 40.0

    ok, ce, re, near = F.match([(130.0, 50.0, None), (105.0, 50.0, 41.0)], P())  # type: ignore[arg-type]
    assert ok and ce == pytest.approx(5.0) and re == pytest.approx(1.0) and near == 2
    ok, ce, re, near = F.match([(120.0, 50.0, 39.0)], P())  # type: ignore[arg-type]
    assert not ok and ce is None and near == 1
    assert F.match([], P()) == (False, None, None, 0)  # type: ignore[arg-type]


def test_the_ball_finder_of_the_checks_loses_a_disc_cut_in_two() -> None:
    img = np.full((800, 1280), 4, np.uint8)
    cv2.circle(img, (400, 400), 40, 200, thickness=-1)
    found, bright = F.ballfind_bright(img)
    assert len(found) == 1 and bright[400, 400]
    cv2.rectangle(img, (396, 300), (404, 500), 4, thickness=-1)  # a dark band of 9 px
    found, bright = F.ballfind_bright(img)
    assert not bright[400, 400]
    # Each half is not round: no position at the centre of the ball.
    assert all(math.dist(p[:2], (400, 400)) > 10 for p in found)


def test_worst_orientations_put_a_band_through_the_centre_and_on_the_outline() -> None:
    line = F.make_pattern("line-3.5mm", 0.08)
    worst = F.worst_orientations(line, 7, candidates=300)
    centre, pieces, outline = F.proxy_scores(
        line, np.stack([worst["worst-centre"], worst["worst-pieces"], worst["worst-outline"]])
    )
    assert pieces.pieces >= 2 and pieces.largest_piece < 0.6
    assert centre.centre_marked > 0.1
    assert outline.outline_marked > 0.15
    # The band along the outline is seen from its pole: the axis of the band (ball +Z) is
    # almost the view axis.
    assert abs(worst["worst-outline"][2, 2]) > 0.9
    # Random orientations are rotations.
    r = F.random_rotations(np.random.default_rng(1), 5)
    assert np.allclose(np.einsum("nji,njk->nik", r, r), np.eye(3), atol=1e-9)


def test_unknown_pattern_names_are_refused() -> None:
    with pytest.raises(ValueError):
        F.make_pattern("no-such-pattern", 0.08)
    assert F.pattern_family(F.make_pattern("a1", 0.08)) == "dots"
    assert F.pattern_family(F.make_pattern("line-2mm", 0.3)) == "lines"
    assert F.make_pattern("ref-line", 0.3).mark_albedo == 0.3


def test_the_default_folder_is_in_the_folder_of_the_study() -> None:
    out = F.default_out()
    assert out.parts[-3:] == ("docs", "vision-marking-pattern-study", "fragment")


@pytest.fixture(scope="module")
def small_run(tmp_path_factory: pytest.TempPathFactory):
    out = tmp_path_factory.mktemp("fragment")
    rows, summary = F.run(
        ("ref-line",),
        (0.08,),
        out,
        seed=3,
        orientations=1,
        distances=(0.7,),
        worst=False,
        settings=RenderSettings(supersample=2, blur_samples=2),
    )
    return out, rows, summary


def test_a_small_scene_with_the_real_finders(small_run) -> None:
    _, rows, _ = small_run
    by = {(r["scene"], r["camera"], r["finder"], r["image"]): r for r in rows}
    # The plain ball: each finder finds it at 0.7 m (the scene is in the range of the finders).
    for cam in ("a", "b"):
        assert by[("tee", cam, "teewatch", "")]["found_plain"] == "1"
        assert by[("tee", cam, "teewatch", "")]["state_plain"] == "still"
        assert by[("rest", cam, "classic", "")]["found_plain"] == "1"
        assert by[("frame", cam, "ball_seen", "")]["found_plain"] == "1"
    flights = [r for r in rows if r["scene"] == "flight"]
    assert flights and all(r["found_plain"] == "1" for r in flights if r["finder"] == "classic")
    for r in rows:
        if r["scene"] != "frame":
            assert 0.0 <= float(r["largest_piece_share"]) <= 1.0
            assert 0.0 <= float(r["dark_share"]) <= 1.0
            assert float(r["ball_diameter_px"]) == pytest.approx(81.0, abs=8.0)


def test_the_columns_of_the_csv_files(small_run) -> None:
    out, rows, summary = small_run
    with open(out / "fragment.csv", newline="", encoding="utf-8") as fh:
        header = next(csv.reader(fh))
    assert header[:18] == [
        "pattern",
        "mark_albedo",
        "distance_m",
        "camera",
        "ball_diameter_px",
        "scene",
        "finder",
        "orientation",
        "found",
        "found_plain",
        "centre_err_px",
        "centre_err_plain_px",
        "radius_err_px",
        "radius_err_plain_px",
        "pieces",
        "largest_piece_share",
        "dark_share",
        "outline_dark_share",
    ]
    assert tuple(header) == F.ROW_COLUMNS
    with open(out / "fragment_summary.csv", newline="", encoding="utf-8") as fh:
        srows = list(csv.DictReader(fh))
    assert len(srows) == len(summary)
    assert {r["scene"] for r in srows} == set(F.SCENES)
    assert sum(int(r["count"]) for r in srows) == len(rows)
    for r in srows:
        assert 0.0 <= float(r["found_share"]) <= 1.0
        assert r["family"] == "lines" and r["orientation_set"] == "random"
