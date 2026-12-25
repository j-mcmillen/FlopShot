"""The command ``compare`` of the benchmark of Vision 4 (issue #416;
``flopshot.benchmark.vision4_compare``; vision-design.md section 12.5.2).

Each test writes two small reports (``shots.csv`` and ``run.json``) by hand: no render and no
analysis. Each rule has a test that breaks it and a test of a change that it permits. The committed
report is compared with itself.
"""

from __future__ import annotations

import argparse
import csv
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from flopshot.benchmark import vision4_compare as vc
from flopshot.benchmark.vision4 import KEY_NAMES, KEYS, SHOT_COLUMNS

COMMITTED = Path(__file__).resolve().parents[2] / "docs" / "vision-benchmark-vision-4"
PC = {"cpu_count": 4, "processor": "Test Processor 1"}

Row = dict[str, str]
Change = Callable[[Row], None]


def _row(set_name: str, record: int, profile: str = "study", distance: str = "0.50") -> Row:
    """A good shot: ``measured``, inside the limits, errors that grow with the record."""
    row = dict.fromkeys(SHOT_COLUMNS, "")
    row |= {
        "profile": profile,
        "distance_m": distance,
        "set": set_name,
        "session": f"2026-12-20_193005_{set_name}",
        "record": str(record),
        "session_seed": "720011000",
        "two_cameras": "yes",
        "result": "ok",
        "analysis_ms": "1000",
    }
    for i, k in enumerate(KEYS):
        row[f"{k}_truth"] = str(10.0 + record + i)
        row[f"{k}_status"] = "measured"
        # Signed: the comparison must use the absolute values.
        row[f"{k}_error"] = str((-1) ** record * 0.001 * record)
    return row


def _rows(count: int = 40, sets: tuple[str, ...] = ("full-driver", "club-cover")) -> list[Row]:
    return [_row(s, n) for s in sets for n in range(1, count + 1)]


def _write(folder: Path, rows: list[Row], *, times: bool = True, **meta: Any) -> Path:
    """``times`` False: a report of before issue #416 (no ``analysis_ms`` and no ``computer``)."""
    folder.mkdir(parents=True, exist_ok=True)
    # ``SHOT_COLUMNS`` has ``analysis_ms`` at its end since issue #416: a report of before does
    # not have the column.
    old = [c for c in SHOT_COLUMNS if c != "analysis_ms"]
    columns = [*old, "analysis_ms"] if times else old
    with (folder / "shots.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, columns, lineterminator="\n", extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    data = {
        "commit": "0123abc",
        "jobs": 3,
        "platform": "Linux x86_64, Python 3.13",
        "versions": [
            {
                "analysis_version": "0.7.0",
                "settings_version": "0.8.0",
                "detector": "classic",
                "detector_version": "1.6.0",
                "shots": len(rows),
            }
        ],
    }
    if times:
        data["computer"] = PC
    (folder / "run.json").write_text(json.dumps(data | meta), encoding="utf-8")
    return folder


def _compare(tmp_path: Path, change: Change | None = None, **kw: Any) -> vc.Comparison:
    """The baseline against the same rows after ``change`` of each row."""
    rows = _rows(**kw)
    base = _write(tmp_path / "base", rows)
    now = [dict(r) for r in rows]
    for r in now:
        if change is not None:
            change(r)
    return vc.compare(vc.read_report(base), vc.read_report(_write(tmp_path / "run", now)))


def _rules(c: vc.Comparison) -> set[str]:
    return {f.rule for f in c.findings}


def _of(record: int | range, set_name: str = "full-driver") -> Callable[[Row], bool]:
    records = range(record, record + 1) if isinstance(record, int) else record
    return lambda r: r["set"] == set_name and int(r["record"]) in records


def _set(test: Callable[[Row], bool], **values: str) -> Change:
    def change(r: Row) -> None:
        if test(r):
            r.update(values)

    return change


# ---------------------------------------------------------------- the command


def test_no_change_is_exit_0_with_the_versions_and_the_limits(tmp_path, capsys):
    base = _write(tmp_path / "base", _rows())
    run = _write(tmp_path / "run", _rows())
    doc, data = tmp_path / "out" / "c.md", tmp_path / "out" / "c.json"
    argv = ["--baseline", str(base), "--data", str(run), "--complete"]
    assert vc.main([*argv, "--doc", str(doc), "--json", str(data)]) == 0
    out = capsys.readouterr().out
    assert "Comparison with the baseline: no regression (80 shots compared)" in out
    assert "analysis 0.7.0, settings 0.8.0, detector classic 1.6.0 (80 shots)" in out
    for line in vc.limit_lines():
        assert line in out
        assert line in doc.read_text(encoding="utf-8")
    result = json.loads(data.read_text(encoding="utf-8"))
    assert result["ok"] is True
    assert result["compared"] == 80
    assert result["findings"] == []


def test_a_regression_is_exit_1_and_is_in_each_output(tmp_path, capsys):
    base = _write(tmp_path / "base", _rows())
    rows = _rows()
    rows[4]["two_cameras"] = "no"
    run = _write(tmp_path / "run", rows)
    doc, data = tmp_path / "c.md", tmp_path / "c.json"
    argv = ["--baseline", str(base), "--data", str(run), "--doc", str(doc), "--json", str(data)]
    assert vc.main(argv) == 1
    assert "REGRESSION lost: study 0.50 m full-driver" in capsys.readouterr().out
    assert "**Result: regression, findings: 1" in doc.read_text(encoding="utf-8")
    (finding,) = json.loads(data.read_text(encoding="utf-8"))["findings"]
    assert finding["rule"] == "lost"
    assert "records 5" in finding["text"]


def test_the_subcommand_of_the_join(tmp_path):
    parser = argparse.ArgumentParser()
    vc.add_parser(parser.add_subparsers(dest="command", required=True))
    base = _write(tmp_path / "base", _rows(2))
    args = parser.parse_args(["compare", "--baseline", str(base), "--data", str(base)])
    assert args.command == "compare"
    assert vc.run(args) == 0
    with pytest.raises(SystemExit) as stop:
        parser.parse_args(["compare", "--data", str(base)])
    assert stop.value.code == 2


def test_the_output_tells_what_is_not_compared(tmp_path, capsys):
    base = _write(tmp_path / "base", _rows())
    doc = tmp_path / "c.md"
    assert vc.main(["--baseline", str(base), "--data", str(base), "--doc", str(doc)]) == 0
    for text in (capsys.readouterr().out, doc.read_text(encoding="utf-8")):
        assert "Not compared: the errors of the results from one camera and the uncert" in text


SIDES = [("base", "the baseline"), ("run", "the run")]


@pytest.mark.parametrize(("side", "name"), SIDES)
@pytest.mark.parametrize("complete", [True, False])
def test_a_report_that_is_not_complete(tmp_path, capsys, side, name, complete):
    """A fault with ``--complete``, a warning without it."""
    for s, _ in SIDES:
        _write(tmp_path / s, _rows(), complete=s != side)
    doc = tmp_path / "c.md"
    argv = ["--baseline", str(tmp_path / "base"), "--data", str(tmp_path / "run")]
    argv += ["--doc", str(doc)] + ["--complete"] * complete
    assert vc.main(argv) == int(complete)
    out, text = capsys.readouterr().out, doc.read_text(encoding="utf-8")
    assert out.index("  complete: no") < out.index("Compared:")
    assert (out.index("  complete: no") < out.index("  complete: yes")) is (side == "base")
    assert ("| Complete | no | yes |" if side == "base" else "| Complete | yes | no |") in text
    assert (f"REGRESSION not complete: {name}: the report is not complete" in out) is complete
    assert (f"| not complete | {name} | the report is not complete" in text) is complete
    assert (f"WARNING: {name} is not complete" in out) is not complete
    assert (f"**Warning: {name} is not complete" in text) is not complete


@pytest.mark.parametrize("complete", [True, False])
@pytest.mark.parametrize("meta", [{}, {"complete": None}, {"complete": True}])
def test_a_report_that_is_complete_or_does_not_tell_it(tmp_path, capsys, meta, complete):
    base = _write(tmp_path / "base", _rows(), **meta)
    argv = ["--baseline", str(base), "--data", str(base), *(["--complete"] * complete)]
    assert vc.main(argv) == 0
    out = capsys.readouterr().out
    assert out.count("  complete: " + ("yes" if meta.get("complete") else "not known")) == 2
    assert "WARNING" not in out


def test_the_committed_report_against_itself_is_exit_0(capsys):
    argv = ["--baseline", str(COMMITTED), "--data", str(COMMITTED), "--complete"]
    assert vc.main(argv) == 0
    out = capsys.readouterr().out
    assert "no regression" in out
    assert out.count("  complete: yes") == 2


def _no_file(folder: Path) -> None:
    (folder / "shots.csv").unlink()


def _no_meta(folder: Path) -> None:
    (folder / "run.json").unlink()


def _bad_json(folder: Path) -> None:
    (folder / "run.json").write_text("{", encoding="utf-8")


def _json_list(folder: Path) -> None:
    (folder / "run.json").write_text("[]", encoding="utf-8")


def _no_column(folder: Path) -> None:
    p = folder / "shots.csv"
    p.write_text(p.read_text(encoding="utf-8").replace("vla_deg_error", "x", 1), encoding="utf-8")


def _short_row(folder: Path) -> None:
    p = folder / "shots.csv"
    p.write_text(p.read_text(encoding="utf-8").rstrip("\n")[:-20], encoding="utf-8")


def _not_text(folder: Path) -> None:
    (folder / "shots.csv").write_bytes(b"\xff\xfe\x00")


def _same_shot_two_times(folder: Path) -> None:
    p = folder / "shots.csv"
    text = p.read_text(encoding="utf-8")
    p.write_text(text + text.splitlines()[-1] + "\n", encoding="utf-8")


@pytest.mark.parametrize(
    "damage",
    [
        _no_file,
        _no_meta,
        _bad_json,
        _json_list,
        _no_column,
        _short_row,
        _not_text,
        _same_shot_two_times,
    ],
)
@pytest.mark.parametrize("side", ["base", "run"])
def test_a_report_that_cannot_be_read_is_exit_1(tmp_path, capsys, damage, side):
    base = _write(tmp_path / "base", _rows(3))
    run = _write(tmp_path / "run", _rows(3))
    damage(tmp_path / side)
    assert vc.main(["--baseline", str(base), "--data", str(run)]) == 1
    assert "cannot read the data tables" in capsys.readouterr().err


def test_an_output_that_cannot_be_written_is_exit_1(tmp_path, capsys):
    base = _write(tmp_path / "base", _rows(3))
    (tmp_path / "file").write_text("", encoding="utf-8")
    doc = tmp_path / "file" / "c.md"
    assert vc.main(["--baseline", str(base), "--data", str(base), "--doc", str(doc)]) == 1
    assert "cannot be written" in capsys.readouterr().err


# ---------------------------------------------------------------- the errors


@pytest.mark.parametrize("key", KEYS)
def test_larger_percentiles_inside_the_limits_are_a_regression(tmp_path, key):
    def change(r: Row) -> None:
        if r["set"] == "full-driver":
            r[f"{key}_error"] = str(2.0 * float(r[f"{key}_error"]))

    c = _compare(tmp_path, change)
    assert _rules(c) == {"error"}
    assert {f.where for f in c.findings} == {"study 0.50 m full-driver"}
    # The largest error is 0.04 to 0.08: more than the floor only for the angles.
    names = [vc._p_name(p) for p in vc.PERCENTILES]
    if key == "ball_speed_mps":
        names.remove("largest")
    assert [f.text.split(", ")[1].split(" of ")[0] for f in c.findings] == names


#: The absolute errors of 21 shots, from the smallest to the largest. With 21 values, the 50th, 90th
#: and 95th percentile are the values number 11, 19 and 20, with no interpolation.
KNOWN = (
    *(0.001 * n for n in range(10)),
    0.05,
    *(0.07 + 0.001 * n for n in range(7)),
    0.1,
    0.2,
    0.3,
)


def _known_errors(key: str, errors: tuple[float, ...]) -> list[Row]:
    """The shots of one set with these errors of ``key``: mixed in the records, with the two
    signs."""
    rows = _rows(len(errors), ("full-driver",))
    for n, e in enumerate(errors):
        rows[n * 8 % len(errors)][f"{key}_error"] = str(-e if n % 2 else e)
    return rows


@pytest.mark.parametrize("key", KEYS)
def test_the_values_of_the_percentiles(tmp_path, key):
    base = vc.read_report(_write(tmp_path / "base", _known_errors(key, KNOWN)))
    half = tuple(e / 2 for e in KNOWN)
    run = vc.read_report(_write(tmp_path / "run", _known_errors(key, half)))
    c = vc.compare(base, run)
    assert c.ok
    (cell,) = c.cells
    value = cell.values[KEYS.index(key)]
    assert value.shots == 21
    assert value.baseline == pytest.approx({50: 0.05, 90: 0.1, 95: 0.2, 100: 0.3})
    assert value.run == pytest.approx({50: 0.025, 90: 0.05, 95: 0.1, 100: 0.15})
    name = KEY_NAMES[key]
    assert f"{name} 0.2 to 0.1, largest 0.3 to 0.15" in vc.text_output(c)
    row = f"| {name} | 21 | 0.05 to 0.025 | 0.1 to 0.05 | 0.2 to 0.1 | 0.3 to 0.15 |"
    assert row in vc.markdown(c)
    assert "| Shots | p50 | p90 | p95 | largest |" in vc.markdown(c)


@pytest.mark.parametrize("key", KEYS)
@pytest.mark.parametrize(
    ("index", "error", "name"),
    [(10, 0.069, "p50"), (18, 0.19, "p90"), (19, 0.29, "p95"), (20, 0.48, "largest")],
)
def test_only_one_percentile_that_is_larger_gives_its_own_finding(
    tmp_path, key, index, error, name
):
    worse = tuple(error if n == index else e for n, e in enumerate(KNOWN))
    base = vc.read_report(_write(tmp_path / "base", _known_errors(key, KNOWN)))
    c = vc.compare(base, vc.read_report(_write(tmp_path / "run", _known_errors(key, worse))))
    (finding,) = c.findings
    assert (finding.rule, finding.where) == ("error", "study 0.50 m full-driver")
    before = KNOWN[index]
    text = f"{KEY_NAMES[key]}, {name} of |error| of 21 shots: {before:g} to {error:g} "
    assert finding.text.startswith(text)


def test_smaller_errors_and_a_small_noise_are_not_a_regression(tmp_path):
    def change(r: Row) -> None:
        for k in KEYS:
            f = 0.5 if r["set"] == "full-driver" else 1.05
            r[f"{k}_error"] = str(f * float(r[f"{k}_error"]))

    assert _compare(tmp_path, change).ok


def test_a_large_factor_of_a_small_error_is_not_a_regression(tmp_path):
    def small(r: Row, f: float) -> Row:
        return r | {f"{k}_error": str(f * int(r["record"])) for k in KEYS}

    base = _write(tmp_path / "base", [small(r, 1e-5) for r in _rows()])
    run = _write(tmp_path / "run", [small(r, 3e-5) for r in _rows()])
    assert vc.compare(vc.read_report(base), vc.read_report(run)).ok


def test_a_small_change_of_the_50th_percentile_is_not_a_regression(tmp_path):
    """The measured case of ``ERROR_FLOOR``: 0.0107 to 0.0143 % of the ball speed."""

    def report(name: str, error: str) -> vc.Report:
        rows = [r | {"ball_speed_mps_error": error} for r in _rows()]
        return vc.read_report(_write(tmp_path / name, rows))

    base = report("base", "0.0107")
    assert vc.compare(base, report("small", "0.0143")).ok
    c = vc.compare(base, report("large", "0.0217"))
    assert [f.text.split(", ")[1].split(" of ")[0] for f in c.findings[:3]] == ["p50", "p90", "p95"]


def test_one_larger_error_is_found_with_a_few_shots_only_as_the_largest(tmp_path):
    c = _compare(tmp_path, _set(_of(2), ball_speed_mps_error="-0.4"), count=2)
    assert [(f.rule, "largest" in f.text) for f in c.findings] == [("error", True)]


# ---------------------------------------------------------------- the status and the shots


def test_measured_to_estimated(tmp_path):
    # 40 shots: 2 % rounded up is 1 shot of the cell; 80 shots: 0.5 % rounded up is 1 shot.
    one = _compare(tmp_path / "1", _set(_of(3), hla_deg_status="estimated"))
    assert one.ok
    assert one.cells[0].status_lost == (3,)
    assert one.cells[0].values[2].status_changes == {"measured to estimated": 1}
    two = _compare(tmp_path / "2", _set(_of(range(3, 5)), hla_deg_status="estimated"))
    assert [(f.rule, f.where) for f in two.findings] == [
        ("status", "study 0.50 m full-driver"),
        ("status", "all the shots"),
    ]


def test_one_lower_status_in_each_of_two_cells_is_a_regression_of_all_the_shots(tmp_path):
    c = _compare(tmp_path, lambda r: _set(_of(3, r["set"]), vla_deg_status="estimated")(r))
    assert [(f.rule, f.where) for f in c.findings] == [("status", "all the shots")]


def test_estimated_to_measured_is_not_a_regression(tmp_path):
    rows = [r | {"vla_deg_status": "estimated"} for r in _rows()]
    base = vc.read_report(_write(tmp_path / "base", rows))
    c = vc.compare(base, vc.read_report(_write(tmp_path / "run", _rows())))
    assert c.ok
    assert len(c.cells[0].status_gained) == 40


def test_a_new_measured_value_outside_its_limit(tmp_path):
    c = _compare(tmp_path, _set(_of(7), vla_deg_error="-0.5"))
    assert {"measured outside", "outside"} <= _rules(c)
    assert c.cells[0].measured_outside == (7,)


def test_a_measured_value_that_was_outside_before_is_not_new(tmp_path):
    rows = _rows()
    rows[6]["vla_deg_error"] = "0.6"
    folder = _write(tmp_path / "base", rows)
    c = vc.compare(vc.read_report(folder), vc.read_report(folder))
    assert c.ok


def test_an_estimated_value_that_goes_outside_the_limit(tmp_path):
    rows = [r | {f"{k}_status": "estimated" for k in KEYS} for r in _rows()]
    base = vc.read_report(_write(tmp_path / "base", rows))
    rows[6] = rows[6] | {"hla_deg_error": "0.6"}
    c = vc.compare(base, vc.read_report(_write(tmp_path / "run", rows)))
    assert "outside" in _rules(c)
    assert "measured outside" not in _rules(c)


def test_outside_a_limit_and_without_a_value_are_two_counts(tmp_path):
    # Issue #415: no ball speed any more (records 5 and 6). Record 7 goes outside a limit, and
    # record 8 too, with no ball speed: it is only in the first count.
    no_speed = {"ball_speed_mps_status": "none", "ball_speed_mps_error": ""}

    def change(r: Row) -> None:
        _set(_of(range(5, 7)), **no_speed)(r)
        _set(_of(7), hla_deg_error="-0.5")(r)
        _set(_of(8), hla_deg_error="0.6", **no_speed)(r)
        _set(_of(3, "club-cover"), **no_speed)(r)

    c = _compare(tmp_path, change)
    cells = {x.cell.set_name: x for x in c.cells}
    driver, cover = cells["full-driver"], cells["club-cover"]
    assert (driver.outside, driver.outside_limit) == ((5, 6, 7, 8), (7, 8))
    assert (driver.value_lost, driver.value_lost_keys) == ((5, 6), {"ball_speed_mps": 2})
    assert (cover.outside, cover.outside_limit, cover.value_lost) == ((3,), (), (3,))
    text = {f.where: f.text for f in c.findings if f.rule == "outside"}
    rule = "from inside the three limits to outside or without a value"
    assert text == {
        "study 0.50 m full-driver": f"{rule}: 4 of 40 shots, permitted 0 (records 5, 6, 7, 8); "
        "outside a limit: 2, without a value: 2 (speed: 2)",
        "study 0.50 m club-cover": f"{rule}: 1 of 40 shots, permitted 0 (records 3); "
        "outside a limit: 0, without a value: 1 (speed: 1)",
    }
    assert any(t.startswith("outside: ") and rule in t for t in vc.limit_lines())
    data = {x["cell"]["set_name"]: x for x in json.loads(vc.json_output(c))["cells"]}
    assert data["full-driver"]["outside_limit"] == [7, 8]
    assert data["full-driver"]["value_lost"] == [5, 6]
    doc = vc.markdown(c)
    assert "| study | 0.50 | full-driver | outside a limit | 7, 8 |" in doc
    assert "| study | 0.50 | full-driver | without a value | 5, 6 |" in doc


def test_a_shot_that_only_goes_outside_a_limit_has_no_lost_value(tmp_path):
    c = _compare(tmp_path, _set(_of(7), vla_deg_error="0.6"))
    assert (c.cells[0].outside_limit, c.cells[0].value_lost) == ((7,), ())
    (text,) = (f.text for f in c.findings if f.rule == "outside")
    assert text.endswith("(records 7); outside a limit: 1, without a value: 0")


def test_a_lost_shot_and_a_gained_shot(tmp_path):
    none = {f"{k}_{f}": v for k in KEYS for f, v in (("status", "none"), ("error", ""))}
    bad = {"two_cameras": "no", "result": "failed", **none}
    rows = _rows()
    good = vc.read_report(_write(tmp_path / "good", rows))
    rows[9] = rows[9] | bad
    worse = vc.read_report(_write(tmp_path / "worse", rows))
    lost = vc.compare(good, worse)
    assert _rules(lost) == {"lost"}
    assert lost.cells[0].lost == (10,)
    gained = vc.compare(worse, good)
    assert gained.ok
    assert gained.cells[0].gained == (10,)


def test_a_new_error_of_the_analysis(tmp_path):
    c = _compare(tmp_path, _set(_of(1), two_cameras="no", analysis_error="ValueError: x"))
    assert _rules(c) == {"lost", "analysis error"}


def test_new_and_not_run_shots_with_and_without_complete(tmp_path):
    base = vc.read_report(_write(tmp_path / "base", _rows(40)))
    small = vc.read_report(_write(tmp_path / "run", _rows(2, ("full-driver", "full-scene"))))
    c = vc.compare(base, small)
    assert c.ok
    assert c.compared == 2
    assert c.new == {"study 0.50 m full-scene": 2}
    assert c.not_run == {"study 0.50 m full-driver": 38, "study 0.50 m club-cover": 40}
    full = vc.compare(base, small, complete=True)
    assert [(f.rule, f.where) for f in full.findings] == [
        ("not run", "study 0.50 m full-driver"),
        ("not run", "study 0.50 m club-cover"),
    ]


def test_the_session_name_is_not_a_part_of_the_identity(tmp_path):
    assert _compare(tmp_path, lambda r: r.update(session="another date")).compared == 80


@pytest.mark.parametrize("column", ["session_seed", "vla_deg_truth"])
def test_another_plan_of_the_shot_is_not_compared(tmp_path, column):
    rows = _rows()
    base = vc.read_report(_write(tmp_path / "base", rows))
    rows[0] = rows[0] | {column: "99", "two_cameras": "no"}
    run = vc.read_report(_write(tmp_path / "run", rows))
    c = vc.compare(base, run)
    assert c.ok
    assert c.compared == 79
    assert c.changed == {"study 0.50 m full-driver": 1}
    assert _rules(vc.compare(base, run, complete=True)) == {"changed"}


def test_no_shot_to_compare_is_a_fault(tmp_path):
    base = vc.read_report(_write(tmp_path / "base", _rows(2, ("full-driver",))))
    run = vc.read_report(_write(tmp_path / "run", _rows(2, ("full-woods",))))
    assert _rules(vc.compare(base, run)) == {"no shots"}
    empty = vc.read_report(_write(tmp_path / "empty", []))
    assert _rules(vc.compare(empty, empty)) == {"no shots"}


# ---------------------------------------------------------------- the time


def _slower(ms: dict[str, int]) -> Change:
    return lambda r: r.update(analysis_ms=str(ms[r["set"]]))


def test_a_set_that_is_slower_than_the_full_swings(tmp_path):
    c = _compare(tmp_path, _slower({"full-driver": 1000, "club-cover": 1600}))
    assert [(f.rule, f.where) for f in c.findings] == [("time", "study 0.50 m club-cover")]
    assert c.cells[1].time.ratio == pytest.approx(1.6)
    assert c.cells[1].time.relative == pytest.approx(1.6)


def test_a_slower_computer_does_not_change_the_relative_time(tmp_path):
    base = vc.read_report(_write(tmp_path / "base", _rows()))
    rows = [r | {"analysis_ms": "2500"} for r in _rows()]
    other = _write(tmp_path / "run", rows, computer=PC | {"processor": "Test Processor 2"})
    c = vc.compare(base, vc.read_report(other))
    assert c.ok
    assert not c.same_computer
    assert c.cells[1].time.relative == pytest.approx(1.0)


FASTER = {"full-driver": 500, "club-cover": 1000}


def test_faster_full_swings_on_the_same_computer_are_not_a_regression(tmp_path):
    c = _compare(tmp_path, _slower(FASTER))
    assert c.same_computer
    assert c.cells[1].time.relative == pytest.approx(2.0)
    assert c.ok


@pytest.mark.parametrize(("ms", "bad"), [(1000, 0), (1049, 0), (1050, 1), (1200, 1)])
def test_faster_full_swings_and_a_cell_that_is_slower_itself(tmp_path, ms, bad):
    c = _compare(tmp_path, _slower(FASTER | {"club-cover": ms}))
    assert [(f.rule, f.where) for f in c.findings] == [("time", "study 0.50 m club-cover")] * bad


OTHER = PC | {"processor": "Test Processor 2"}


@pytest.mark.parametrize("meta", [{"computer": OTHER}, {"jobs": 4}])
def test_faster_full_swings_on_another_computer_are_found(tmp_path, meta):
    """The absolute times cannot be compared there: the rule has only the relative time."""
    base = vc.read_report(_write(tmp_path / "base", _rows()))
    rows = [r | {"analysis_ms": str(FASTER[r["set"]])} for r in _rows()]
    c = vc.compare(base, vc.read_report(_write(tmp_path / "run", rows, **meta)))
    assert not c.same_computer
    (finding,) = c.findings
    assert (finding.rule, finding.where) == ("time", "study 0.50 m club-cover")
    assert "another computer, or one that is not known" in finding.text
    assert "this cannot be examined" in vc.text_output(c)


@pytest.mark.parametrize(("ms", "same", "bad"), [(1400, 1, 0), (1600, 1, 1), (4100, 0, 1)])
def test_the_absolute_time_of_the_full_swings(tmp_path, ms, same, bad):
    base = vc.read_report(_write(tmp_path / "base", _rows()))
    rows = [r | {"analysis_ms": str(ms)} for r in _rows()]
    run = vc.read_report(_write(tmp_path / "run", rows, jobs=3 if same else 4))
    c = vc.compare(base, run)
    assert c.same_computer is bool(same)
    assert [f.where for f in c.findings] == ["the sets of full swings"] * bad


def test_without_full_swings_the_absolute_time_of_each_set(tmp_path):
    c = _compare(tmp_path, _slower({"club-cover": 1600}), sets=("club-cover",))
    assert c.cells[0].time.relative is None
    assert [(f.rule, f.where) for f in c.findings] == [("time", "study 0.50 m club-cover")]


def test_a_few_shots_or_a_few_milliseconds_give_no_time_regression(tmp_path):
    assert _compare(tmp_path / "a", _slower({"full-driver": 1000, "club-cover": 9000}), count=5).ok
    base = [r | {"analysis_ms": "20"} for r in _rows()]
    run = [r | {"analysis_ms": "60" if r["set"] == "club-cover" else "20"} for r in _rows()]
    c = vc.compare(
        vc.read_report(_write(tmp_path / "b", base)), vc.read_report(_write(tmp_path / "r", run))
    )
    assert c.ok


def test_a_time_that_is_not_known_is_not_a_fault(tmp_path, capsys):
    old = _write(tmp_path / "old", _rows(), times=False)
    rows = _rows()
    rows[0]["analysis_ms"] = ""
    new = _write(tmp_path / "new", rows)
    for base, run in ((old, new), (new, old), (old, old)):
        assert vc.main(["--baseline", str(base), "--data", str(run), "--complete"]) == 0
        assert "time not known" in capsys.readouterr().out
    report = vc.read_report(new)
    assert vc.compare(report, report).cells[0].time.shots == 39


@pytest.mark.parametrize("processor", ["", "x86_64", "AMD64"])
def test_a_processor_that_is_only_a_type_is_not_the_same_computer(processor):
    meta = {"computer": {"cpu_count": 4, "processor": processor}, "platform": "p", "jobs": 1}
    assert not vc.same_computer(meta, meta)
    known = meta | {"computer": PC}
    assert vc.same_computer(known, known)
    assert not vc.same_computer(known, known | {"jobs": 2})
    assert not vc.same_computer(known, {})
