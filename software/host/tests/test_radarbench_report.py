"""The evaluation and the reports of the radar bench (issue #413).

The runs need the C code: ``software/firmware/test/radar_replay.c`` with the detectors of
``software/firmware/main``. With no C compiler these tests are skipped.
"""

from __future__ import annotations

import csv
import hashlib
import json
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from test_radarbench_replay import FS, make_replayer, tone

from flopshot.radarbench import report
from flopshot.radarbench.format import BenchCase, BenchSet, write_set
from flopshot.radarbench.replay import ParameterError, Replayer
from flopshot.radarbench.replay_grid import GridOptions, points
from flopshot.radarbench.report import GroupBy, classify, evaluate, write_report
from flopshot.radarbench.report_markdown import markdown

SWING = BenchCase("s", "swing", 0, impact_us=100_000.0, motion_from_us=20_000.0,
                  swing_from_us=50_000.0)  # fmt: skip


@pytest.mark.parametrize(
    ("first_us", "expected"),
    [
        (92_000.0, "in_time"),
        (96_000.0, "in_time"),  # the two limits are in the class
        (88_000.0, "in_time"),
        (96_001.0, "late"),
        (99_999.0, "late"),
        (87_999.0, "early"),
        (50_000.0, "early"),
        (49_999.0, "false"),
        (100.0, "false"),
        (100_000.0, "after_impact"),
        (140_000.0, "after_impact"),
        (None, "missed"),
    ],
)
def test_the_classes(first_us: float | None, expected: str) -> None:
    name, lead = classify(first_us, SWING, 4.0, 12.0)
    assert name == expected
    assert lead == (None if first_us is None else pytest.approx((100_000 - first_us) / 1000))


def test_the_classes_with_no_start_of_the_downswing() -> None:
    case = replace(SWING, swing_from_us=None)
    assert classify(49_000.0, case, 4.0, 12.0)[0] == "early"
    assert classify(19_000.0, case, 4.0, 12.0)[0] == "false"  # before the first movement
    assert classify(19_000.0, replace(case, motion_from_us=None), 4.0, 12.0)[0] == "early"


def test_the_groups() -> None:
    def cases(*values: object) -> list[BenchCase]:
        return [replace(SWING, params={} if v is None else {"v": v}) for v in values]

    few = cases(40, 30.5, 40, None, "x")
    assert GroupBy("v").labels(few) == ["40", "30.5", "40", "(no value)", "x"]
    assert GroupBy("v").order(few) == ["30.5", "40", "x", "(no value)"]
    bins = GroupBy("v", (40.0, 30.0))
    assert bins.labels(cases(29, 30, 39.9, 40)) == [
        "less than 30",
        "30 to 40",
        "30 to 40",
        "40 or more",
    ]
    many = GroupBy("v")
    assert many.order(cases(*range(9))) == ["less than 2", "2 to 4", "4 to 6", "6 or more"]


# ---------------------------------------------------------------- a small set


@pytest.fixture(scope="module")
def replayer(tmp_path_factory: pytest.TempPathFactory) -> Replayer:
    return make_replayer(tmp_path_factory.mktemp("radar-replay"))


N = FS // 2
TONE = 60 * 240  # the frame of the start of the tone: 300 ms


def made_up_cases() -> list[tuple[BenchCase, np.ndarray]]:
    """v0 at its defaults, phase 0: the first detection is at 315 ms in each case with a tone."""

    def case(name: str, impact_ms: float, swing_from_ms: float, speed: float) -> BenchCase:
        return BenchCase(
            name,
            "swing" if name != "false" else "address_then_swing",
            N,
            impact_us=impact_ms * 1000,
            motion_from_us=200_000.0,
            swing_from_us=swing_from_ms * 1000,
            params={"speed": speed},
        )

    loud = tone(N, 6000.0, 60_000.0, TONE)
    quiet = tone(N, 6000.0, 0.0)
    return [
        (case("in_time", 323, 250, 30), loud),
        (case("late", 317, 250, 30), loud),
        (case("early", 335, 250, 40), loud),
        (case("false", 400, 350, 40), loud),
        (case("after", 311, 250, 40), loud),
        (case("missed", 323, 250, 50), quiet),
        (BenchCase("walk", "walk", N, motion_from_us=300_000.0), loud),
        (BenchCase("noise", "noise", N), quiet),
    ]


@pytest.fixture(scope="module")
def bench(tmp_path_factory: pytest.TempPathFactory) -> BenchSet:
    folder = tmp_path_factory.mktemp("sets") / "small"
    return write_set(folder, {"name": "made-up", "seed": 1}, made_up_cases())


def _grid(replayer: Replayer, **options) -> dict:
    return points([replayer.detector("v0")], GridOptions(**options), default_grid=True)


def test_the_numbers_of_a_set_with_each_class(replayer: Replayer, bench: BenchSet) -> None:
    result = evaluate(replayer, bench, _grid(replayer, blocks=["3"], threshold=["6"]), [0],
                      group_by=GroupBy("speed"))  # fmt: skip
    (d,) = result.data["detectors"]
    (p,) = d["points"]
    swings = p["swings"]
    assert swings["counts"] == dict.fromkeys(report.CLASSES, 1)
    assert swings["rates"]["late"] == pytest.approx(1 / 6, abs=1e-6)
    assert swings["cases_in_time_at_each_phase"] == 1
    # The leads of in_time, late, early and after_impact: 8, 2, 20 and -4 ms.
    assert swings["lead_ms"]["count"] == 4
    assert (swings["lead_ms"]["min"], swings["lead_ms"]["max"]) == (-4.0, 20.0)
    assert swings["lead_ms"]["median"] == 5.0
    assert p["others"]["cases_with_detection"] == 1
    assert p["others"]["detections"] == p["by_kind"]["walk"]["detections"] > 1
    assert p["by_kind"]["noise"]["cases_with_detection"] == 0
    assert p["by_kind"]["address_then_swing"]["counts"]["false"] == 1
    assert [(g["group"], g["cases"]) for g in p["groups"]] == [("30", 2), ("40", 3), ("50", 1)]
    classes = {r["case"]: r["class"] for r in result.runs if r["point"] == "default"}
    assert classes == {
        "in_time": "in_time", "late": "late", "early": "early", "false": "false",
        "after": "after_impact", "missed": "missed", "walk": "", "noise": "",
    }  # fmt: skip


def test_the_limits_and_the_phases(replayer: Replayer, bench: BenchSet) -> None:
    grid = _grid(replayer, blocks=["3"], threshold=["6"])
    result = evaluate(replayer, bench, grid, [0, 120], lead_min_ms=1.0, lead_max_ms=30.0)
    swings = result.data["detectors"][0]["points"][0]["swings"]
    assert (swings["cases"], swings["runs"]) == (6, 12)
    assert swings["counts"]["in_time"] >= 5
    assert swings["counts"]["missed"] == 2
    for limits in ((-1.0, 5.0), (5.0, 4.0), (0.0, float("nan"))):
        with pytest.raises(ParameterError):
            evaluate(replayer, bench, grid, [0], lead_min_ms=limits[0], lead_max_ms=limits[1])


def test_the_best_point_first_has_no_detection_in_the_other_cases(
    replayer: Replayer, bench: BenchSet
) -> None:
    # The threshold 1e6 gives no detection: no false one, and no swing.
    grid = _grid(replayer, blocks=["3"], threshold=["6,1e6"])
    (d,) = evaluate(replayer, bench, grid, [0]).data["detectors"]
    assert (d["default"], d["best"]) == (0, 1)
    assert d["points"][1]["swings"]["counts"]["missed"] == 6
    # With only swings, the class in_time decides, and the defaults win against an equal point.
    only = replace(bench, cases=bench.cases[:1])
    grid = _grid(replayer, blocks=["3"], threshold=["7,1e6"])
    data = evaluate(replayer, only, grid, [0]).data
    assert data["detectors"][0]["best"] == 0
    assert "The set has only swings" in markdown(data)


def test_a_set_with_no_swing(replayer: Replayer, bench: BenchSet) -> None:
    other = replace(bench, cases=bench.cases[-2:])
    data = evaluate(replayer, other, _grid(replayer), [0]).data
    swings = data["detectors"][0]["points"][0]["swings"]
    assert swings["rates"]["in_time"] is None
    assert swings["lead_ms"] == dict.fromkeys(("min", "p5", "median", "p95", "max")) | {"count": 0}
    assert "The set has no swing" in markdown(data)
    with pytest.raises(ParameterError, match="no case"):
        evaluate(replayer, replace(bench, cases=()), _grid(replayer), [0])


def test_the_files_of_a_report(replayer: Replayer, bench: BenchSet, tmp_path: Path) -> None:
    grid = _grid(replayer, blocks=["2,3"])
    texts = []
    for name, jobs in (("a", 1), ("b", 4)):
        result = evaluate(replayer, bench, grid, [0, 80, 160], group_by=GroupBy("speed"), jobs=jobs)
        text = markdown(result.data)
        files = write_report(tmp_path / name, result, text, with_csv=True)
        assert files == ["report.md", "report.json", "grid.csv", "runs.csv"]
        texts.append([(tmp_path / name / f).read_bytes() for f in files])
    assert texts[0] == texts[1]  # the same bytes for each number of processes

    data = json.loads(texts[0][1])
    raw = (bench.folder / "set.json").read_bytes().replace(b"\r\n", b"\n")
    assert data["set"]["set_json_sha256"] == hashlib.sha256(raw).hexdigest()
    assert data["set"]["generator"] == {"name": "made-up", "seed": 1}
    assert data["data_is_a_model"] is True
    text = texts[0][0].decode("utf-8")
    for part in (
        "# Report of the radar club detector v0",
        "is a model. It is not a measurement",
        data["set"]["set_json_sha256"],
        '"seed": 1',
        "They are a decision of the owner",
        "| v0 | defaults | threshold 6, blocks 3 |",
        "| v0 | best point |",
        "`speed`: 40",
        "| `walk` | 1 | 1 |",
    ):
        assert part in text
    assert str(tmp_path) not in text  # no path of a user folder

    with (tmp_path / "a" / "grid.csv").open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == len(grid["v0"]) == len(data["detectors"][0]["points"])
    assert sum(int(r["is_best"]) for r in rows) == 1
    with (tmp_path / "a" / "runs.csv").open(encoding="utf-8", newline="") as f:
        assert len(list(csv.DictReader(f))) == 2 * len(bench.cases) * 3


def test_a_comparison_of_two_detectors(replayer: Replayer, bench: BenchSet) -> None:
    """Two entries of the same data: the text has one part for each detector."""
    data = evaluate(replayer, bench, _grid(replayer, blocks=["3"]), [0]).data
    data["detectors"].append(data["detectors"][0] | {"name": "v9"})
    text = markdown(data)
    assert text.startswith("# Comparison of the radar club detectors v0, v9\n")
    assert "## Detector v0" in text and "## Detector v9" in text
    assert "| v9 | defaults |" in text
