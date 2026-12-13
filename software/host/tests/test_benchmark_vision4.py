"""The benchmark of Vision 4 (task V4-T7, issue #89; vision-design.md section 12.5.2).

- The two readings of "inside the targets", the one-camera rule and the causes of a shot.
- The check of the targets of the two parts (``ci``: rules 1 to 3; ``full``: the "Complete
  when"), with shots made by hand.
- The tables of the report (by set, ball speed, tee position) and the CSV file of the shots.
- ``shot_of`` with the rows of ``benchmark.compare``.
- The command on a small run (``--size ci``, one shot for each session, two processes): the data
  tables, the report made again from the tables, the check.
"""

from __future__ import annotations

import json
import math
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from flopshot.analysis.types import StatusCause
from flopshot.benchmark import vision4
from flopshot.benchmark import vision4_cli as cli
from flopshot.benchmark.compare import RecordOutcome, compare_record
from flopshot.benchmark.interface import BallPositions, Quality, QualityFlag, Result, ShotValue
from flopshot.benchmark.vision4 import (
    ALL_FULL,
    KEYS,
    MILESTONE_SETS,
    Shot,
    Value,
    cause_names,
    cell_rows,
    check,
    markdown,
    part_counts,
    read_shots_csv,
    shot_of,
    shots_csv,
    speed_rows,
    status_rows,
    tee_rows,
)


def _shot(
    *,
    profile: str = "study",
    d: float = 0.5,
    set_name: str = "full-driver",
    record: int = 1,
    two: bool = True,
    cameras: str | None = None,
    status: str = "measured",
    errors: tuple[float, float, float] = (0.1, 0.05, 0.05),
    speed: float = 55.0,
    tee: tuple[float, float] = (0.0, 0.0),
    causes: str = "",
    flags: str = "",
    sigma: float = 0.01,
) -> Shot:
    truths = {"ball_speed_mps": speed, "vla_deg": 12.0, "hla_deg": 1.0}
    values = {
        k: Value(truths[k], truths[k] + 0.0, sigma, status, e)
        for k, e in zip(KEYS, errors, strict=True)
    }
    return Shot(
        profile=profile,
        distance_m=d,
        set_name=set_name,
        session=f"s-{set_name}-{profile}-{d}",
        record=record,
        club="DR",
        seed=7,
        tee_x_m=tee[0],
        tee_y_m=tee[1],
        cameras=("a+b" if two else "a") if cameras is None else cameras,
        two_cameras=two,
        result="ok",
        flags=flags,
        causes=causes,
        analysis_error="",
        values=values,
    )


# ---------------------------------------------------------------- readings and causes


def test_the_two_readings_and_the_one_camera_rule() -> None:
    good = _shot()
    assert good.all_a and good.all_b and good.cause() == ""
    est = _shot(status="estimated", causes="few_ball_images")
    assert est.all_a and not est.all_b
    assert est.cause() == "estimated: few_ball_images"
    # A flag that only lowers the confidence is not a cause when the result gives causes.
    est = _shot(status="estimated", causes="few_ball_images", flags="few_ball_images saturated")
    assert est.cause() == "estimated: few_ball_images"
    assert _shot(status="estimated", flags="rival").cause() == "estimated: rival"
    # A result from one camera does not count in either reading, also with measured values.
    one = _shot(two=False)
    assert not one.all_a and not one.all_b and one.cause() == "one camera"
    none = _shot(two=False, cameras="")
    assert none.source == "no result" and none.cause() == "no result"
    # "No result" comes from the result and the values, not only from cameras_used: a failed
    # result that names one camera and has no values (review of pull request #229, F5).
    failed = replace(_shot(two=False), result="failed", values={k: Value() for k in KEYS})
    assert failed.source == "no result" and failed.cause() == "no result"
    novalue = replace(_shot(two=False), values={k: Value() for k in KEYS})
    assert novalue.source == "no result"
    # The limits: the error must be less than the limit (1 % and 0.5 degrees).
    edge = _shot(errors=(1.0, 0.0, 0.0))
    assert not edge.inside_a("ball_speed_mps") and edge.inside_a("vla_deg")
    assert edge.measured_outside("ball_speed_mps") and edge.cause() == "outside the limit"
    assert not _shot(errors=(0.0, -0.5, 0.0)).all_a
    assert _shot(errors=(-0.99, -0.49, 0.49)).all_b
    # An estimated value outside its limit is not a fault of rule 1.
    assert not _shot(status="estimated", errors=(2.0, 0.0, 0.0)).measured_outside("ball_speed_mps")


def test_the_cause_names_an_uncertainty_above_the_measured_limit() -> None:
    # HLA uncertainty 0.3 degrees: more than the measured limit 0.25 degrees (section 10.2).
    s = _shot(status="estimated", sigma=0.3)
    # The speed limit is 0.5 % of the value: 0.3 m/s of 55 m/s is 0.55 %.
    assert s.sigma_names() == "sigma_speed sigma_VLA sigma_HLA"
    assert s.cause() == "estimated: sigma_speed sigma_VLA sigma_HLA"
    assert _shot(status="estimated", sigma=0.26, speed=60.0).sigma_names() == "sigma_VLA sigma_HLA"
    assert _shot(status="estimated", sigma=0.01).cause() == "estimated, no cause given"


def test_the_cause_names_only_the_causes_of_the_three_values() -> None:
    # Issue #231: ``few_ball_images`` can limit the launch time only (the values do not depend
    # on the flash numbers). It is then not a cause of a value of the report.
    from types import SimpleNamespace

    from flopshot.analysis.types import StatusCause
    from flopshot.benchmark.vision4 import cause_names

    def result(*causes):
        return SimpleNamespace(quality=SimpleNamespace(causes=causes))

    launch = StatusCause("few_ball_images", ("launch_us",), "estimated", "")
    ball = StatusCause(
        "few_ball_images", ("ball_speed_mps", "vla_deg", "launch_us"), "estimated", ""
    )
    hla = StatusCause("one_camera", ("hla_deg",), "estimated", "")
    assert cause_names(result(launch)) == ""
    assert cause_names(result(launch, hla)) == "one_camera"
    assert cause_names(result(ball, hla)) == "few_ball_images one_camera"


def test_the_causes_are_only_the_causes_of_the_three_ball_values() -> None:
    # F6 of the review of pull request #229: a cause of the club speed is not a cause of a
    # ball value. In a CSV file of an earlier run: by the names that only the club has.
    s = _shot(status="estimated", causes="few_ball_images few_club_images")
    assert s.cause() == "estimated: few_ball_images"
    assert _shot(status="estimated", causes="club_no_ball_at_rest").cause() == (
        "estimated, no cause given"
    )
    # From a result: by the keys of each cause.
    causes = (
        StatusCause("few_ball_images", ("ball_speed_mps", "vla_deg", "hla_deg"), "estimated"),
        StatusCause("one_camera", ("club_speed_mps",), "estimated"),
        StatusCause("radar_disagrees", ("ball_speed_mps", "launch_us"), "estimated"),
        StatusCause("few_club_images", ("club_speed_mps",), "none"),
    )
    result = SimpleNamespace(quality=SimpleNamespace(causes=causes))
    assert cause_names(result) == "few_ball_images radar_disagrees"


# ---------------------------------------------------------------- the check


def _ci_shots(bad_a: int = 0, bad_b: int = 0) -> list[Shot]:
    out = []
    for profile in ("study", "study-7"):
        for d in (0.5, 0.7):
            for name in MILESTONE_SETS:
                for rec in (1, 2):
                    out.append(_shot(profile=profile, d=d, set_name=name, record=rec))
    assert len(out) == 48
    for i in range(bad_a):
        out[i] = replace(out[i], two_cameras=False, cameras="a")
    for i in range(bad_a, bad_a + bad_b):
        out[i] = replace(
            out[i], values={k: replace(v, status="estimated") for k, v in out[i].values.items()}
        )
    return out


def test_the_check_of_the_small_part(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(vision4, "CI_MEASURED_MIN", 40)
    lines = check(_ci_shots(), "ci")
    assert [line.rule for line in lines] == ["0", "1", "2", "3"] and all(line.ok for line in lines)
    assert lines[0].text == "the shots of the part: 48 of 48"
    # Rule 2: "95 of 100" of 48 shots is 46: 2 shots outside pass, 3 fail.
    assert check(_ci_shots(bad_a=2), "ci")[2].ok
    lines = check(_ci_shots(bad_a=3), "ci")
    assert not lines[2].ok and "45 of 48" in lines[2].text and "46 required" in lines[2].text
    # Rule 3: reading (b) must be CI_MEASURED_MIN or more.
    assert check(_ci_shots(bad_b=8), "ci")[3].ok
    lines = check(_ci_shots(bad_b=9), "ci")
    assert lines[2].ok and not lines[3].ok and "39 of 48" in lines[3].text
    # Rule 1: one measured value outside its limit fails, whatever the counts.
    shots = _ci_shots()
    shots[5] = replace(
        shots[5], values={**shots[5].values, "hla_deg": Value(1.0, 1.6, 0.1, "measured", 0.6)}
    )
    lines = check(shots, "ci")
    assert not lines[1].ok and "HLA" in lines[1].text and lines[2].ok
    # No shots: the check fails.
    assert not all(line.ok for line in check([], "ci"))
    with pytest.raises(ValueError):
        check(shots, "other")


def test_the_check_requires_each_set_profile_distance_and_shot_of_the_part() -> None:
    # F8 of the review of pull request #229.
    shots = _ci_shots()
    # The distance of a shot comes from its truth: a rounding error of the floating point
    # numbers is not a missing cell.
    near = [replace(s, distance_m=s.distance_m + 1e-12) for s in shots]
    assert all(line.ok for line in check(near, "ci")[:3])
    # A missing set: rule 0 fails, and rule 2 counts the 48 shots of the part.
    no_wedges = [s for s in shots if s.set_name != "full-wedges"]
    lines = check(no_wedges, "ci")
    assert not lines[0].ok and "full-wedges: 0 of 2 shots" in lines[0].text
    assert "40 of 48" in lines[2].text and "46 required" in lines[2].text
    # A missing shot.
    lines = check(shots[1:], "ci")
    assert not lines[0].ok and "47 of 48" in lines[0].text and "1 of 2 shots" in lines[0].text
    # A missing profile.
    assert not check([s for s in shots if s.profile == "study"], "ci")[0].ok
    # A shot that is not in the part (another set).
    extra = [*shots, _shot(set_name="difficult-glare")]
    lines = check(extra, "ci")
    assert not lines[0].ok and "not in the part" in lines[0].text


def _full_shots(bad: dict[tuple[str, float, str], int] | None = None) -> list[Shot]:
    """All the shots of the part ``full``; ``bad``: the number of ``estimated`` shots of a set,
    profile and distance."""
    bad = bad or {}
    out = []
    for profile in ("study", "study-7"):
        for d in (0.5, 0.7):
            for name, n in part_counts("full").items():
                k = bad.get((profile, d, name), 0)
                out += [
                    _shot(
                        profile=profile,
                        d=d,
                        set_name=name,
                        record=i + 1,
                        status="estimated" if i < k else "measured",
                    )
                    for i in range(n)
                ]
    return out


def test_the_check_of_the_full_run_is_the_complete_when() -> None:
    lines = check(_full_shots({("study", 0.7, "full-irons"): 5}), "full")
    # Rule 0, rule 1 and one line of rule 2 for each of the 24 cells.
    assert len(lines) == 26 and all(line.ok for line in lines)
    assert lines[0].text == "the shots of the part: 3000 of 3000"
    irons = next(line for line in lines if "study 0.70 m full-irons" in line.text)
    assert "reading (b) 95 of 100, 95 required (reading (a) 100)" in irons.text
    lines = check(_full_shots({("study", 0.7, "full-irons"): 6}), "full")
    assert [line.text for line in lines if not line.ok] == [
        "study 0.70 m full-irons: reading (b) 94 of 100, 95 required (reading (a) 100)"
    ]
    # A difficult set is reported, not checked by rule 2.
    assert all(
        line.ok for line in check(_full_shots({("study", 0.5, "difficult-out"): 50}), "full")
    )
    # A missing cell fails rule 0 and its line of rule 2.
    shots = [
        s
        for s in _full_shots()
        if not (s.profile == "study-7" and s.distance_m == 0.5 and s.set_name == "tee-offset")
    ]
    lines = check(shots, "full")
    assert not lines[0].ok and "study-7 0.50 m tee-offset: 0 of 100 shots" in lines[0].text
    assert [line.text for line in lines[2:] if not line.ok] == [
        "study-7 0.50 m tee-offset: reading (b) 0 of 100, 95 required (reading (a) 0)"
    ]


# ---------------------------------------------------------------- tables


def test_the_check_of_error_over_uncertainty_of_the_measured_ball_speeds() -> None:
    # Review of pull request #236, F1: value minus truth over the uncertainty, both in m/s (not
    # the error column, which is in percent). Only measured speeds from the two cameras.
    def speed(value: float, sigma: float, **kw) -> Shot:
        s = _shot(sigma=sigma, **kw)
        v = s.values["ball_speed_mps"]
        values = dict(s.values)
        values["ball_speed_mps"] = replace(v, value=value)
        return replace(s, values=values)

    shots = [
        speed(55.0 + 0.02, 0.01, record=1),  # z 2
        speed(55.0 - 0.04, 0.01, record=2),  # z -4
        speed(55.0 + 0.5, 0.01, record=3, status="estimated"),
        speed(55.0 + 0.5, 0.01, record=4, two=False),
    ]
    assert shots[0].speed_z == pytest.approx(2.0)
    assert shots[1].speed_z == pytest.approx(-4.0)
    assert shots[2].speed_z is None and shots[3].speed_z is None
    row = {(r.profile, r.group): r for r in cell_rows(shots)}[("study", "full-driver")]
    assert (row.speed_z_n, row.speed_z_above_3) == (2, 1)
    assert row.speed_z_rms == pytest.approx(math.sqrt(10.0))
    header, line = vision4.cells_csv([row]).splitlines()[:2]
    cols = dict(zip(header.split(","), line.split(","), strict=True))
    assert (cols["speed_z_n"], cols["speed_z_above_3"]) == ("2", "1")
    assert float(cols["speed_z_rms"]) == pytest.approx(3.16, abs=0.01)


def test_the_table_of_each_set_and_of_all_the_full_swings() -> None:
    shots = [
        _shot(set_name="full-driver", record=1),
        _shot(set_name="full-driver", record=2, two=False),
        _shot(set_name="full-driver", record=3, two=False, cameras=""),
        _shot(set_name="tee-offset", record=1, status="estimated"),
        _shot(set_name="difficult-glare", record=1),
        _shot(profile="study-7", set_name="full-driver", record=1),
    ]
    rows = {(r.profile, r.group): r for r in cell_rows(shots)}
    drv = rows[("study", "full-driver")]
    assert (drv.shots, drv.two_cameras, drv.one_camera, drv.no_result) == (3, 1, 1, 1)
    assert (drv.inside_a, drv.inside_b, drv.required, drv.verdict_b) == (1, 1, 3, "fail")
    full = rows[("study", ALL_FULL)]
    assert (full.shots, full.inside_a, full.inside_b) == (4, 2, 1) and full.milestone
    assert not rows[("study", "difficult-glare")].milestone
    order = [(r.profile, r.group) for r in cell_rows(shots)]
    assert order[:4] == [
        ("study", "full-driver"),
        ("study", "tee-offset"),
        ("study", "difficult-glare"),
        ("study", ALL_FULL),
    ]
    assert order[-1] == ("study-7", ALL_FULL)
    st = {(r.profile, r.key): r for r in status_rows(shots)}
    assert (st[("study", "vla_deg")].measured, st[("study", "vla_deg")].estimated) == (3, 1)
    assert st[("study", "vla_deg")].measured_one_camera == 2


def test_the_bins_of_the_ball_speed_and_of_the_tee_position() -> None:
    shots = [
        _shot(speed=25.0, errors=(0.2, 0.0, 0.0)),
        _shot(speed=45.0, errors=(0.4, 0.0, 0.0), record=2),
        _shot(speed=49.9, errors=(-0.8, 0.0, 0.0), record=3),
        _shot(speed=75.0, record=4, two=False, errors=(5.0, 0.0, 0.0)),
        _shot(set_name="tee-offset", tee=(-0.07, 0.04), record=1),
        _shot(set_name="tee-offset", tee=(0.09, -0.04), record=2),
    ]
    rows = {r.group: r for r in speed_rows(shots)}
    assert rows["0 to 30 m/s"].shots == 1
    b = rows["40 to 50 m/s"]
    assert b.shots == 2 and b.max_abs["ball_speed_mps"] == pytest.approx(0.8)
    # A one-camera value is not in the errors of its bin.
    top = rows["70 m/s or more"]
    assert (top.shots, top.two_cameras, top.max_abs["ball_speed_mps"]) == (1, 0, None)
    x = {r.group: r.shots for r in tee_rows(shots, "x")}
    assert x == {"below -40 mm": 1, "70 mm or more": 1}
    y = {r.group: r.shots for r in tee_rows(shots, "y")}
    assert y == {"below -25 mm": 1, "25 mm or more": 1}


def test_the_csv_file_of_the_shots_gives_the_same_shots() -> None:
    shots = [
        _shot(),
        _shot(two=False, causes="few_ball_images", flags="rival", errors=(0.123456, -0.2, 0.3)),
        _shot(cameras="", two=False),
    ]
    shots[2] = replace(shots[2], values={k: Value() for k in KEYS}, tee_x_m=None)
    text = shots_csv(shots)
    back = read_shots_csv(text)
    assert shots_csv(back) == text
    assert back[1].causes == "few_ball_images" and back[1].flags == "rival"
    assert back[1].value("ball_speed_mps").error == pytest.approx(0.123456)
    assert back[2].value("vla_deg") == Value() and back[2].tee_x_m is None
    assert [s.all_a for s in back] == [s.all_a for s in shots]


def test_the_markdown_report_has_the_run_and_the_tables() -> None:
    shots = _ci_shots(bad_a=1)
    meta = {
        "part": "ci",
        "versions": [
            {
                "analysis_version": "9.9.9",
                "settings_version": "8.8.8",
                "detector": "classic",
                "detector_version": "1.0",
                "shots": 48,
            }
        ],
        "commit": "abc123",
        "created_utc": "2026-12-12T00:00:00Z",
        "profiles": ["study", "study-7"],
        "distances_m": [0.5, 0.7],
        "sets": {"full-driver": {"seed": 72001, "session_seeds": [1, 2]}},
        "time_s": {"wall": 10.0, "render": 5.0, "analysis": 5.0},
        "jobs": 2,
        "image_size": "1280 x 800",
        "command": "flopshot-benchmark-v4 run --part ci",
    }
    text = markdown(shots, meta, data_folder="vision-benchmark-vision-4")
    assert text == markdown(shots, meta, data_folder="vision-benchmark-vision-4")
    for part in (
        "# Vision 4 benchmark",
        "analysis 9.9.9, settings 8.8.8, detector classic 1.0",
        "`abc123`",
        "`full-driver` 72001 (sessions 1, 2)",
        "## 2. Result against the targets",
        "## 4. Error against the ball speed",
        "## 5. Error against the tee position",
        "## 6. Why shots are not inside",
        "| `study` | 0.5 m | **all full swings** | 12 | 11 | 1 | 0 | 11 | 11 |",
        "| `study` | 0.5 m | one camera | 1 |",
        "| Sessions | not given |",
        "(analysis 5 s; render 5 s; the analysis",
        "| Profile | D | Only cause | With an estimated value | Flag |",
        '**Result:** reading (b) obeys "95 of 100" in 23 of 24 rows of the "Complete when" '
        "(reading (a): 23 of 24). Shots with a `measured` value outside its limit: 0.",
    ):
        assert part in text, part


# ---------------------------------------------------------------- shot_of


def test_shot_of_takes_the_rows_of_compare() -> None:
    truth = {
        "shot": {"ball_speed_mps": 50.0, "vla_deg": 10.0, "hla_deg": -2.0},
        "geometry": {"distance_m": 0.7},
        "ball_at_rest": {"position_fixture_m": [0.03, -0.01, 0.02]},
    }
    values = {
        "ball_speed_mps": ShotValue("ball_speed_mps", 50.25, 0.1, "measured", 1.0, "stereo"),
        "vla_deg": ShotValue("vla_deg", 10.1, 0.1, "estimated", 1.0, "stereo"),
    }
    result = Result(
        quality=Quality(values=values, result="partial", flags=(QualityFlag("rival"),)),
        analysis_version="1",
        settings_version="1",
        detector="x",
        detector_version="1",
        positions=BallPositions(method="stereo"),
    )
    o = RecordOutcome("full-irons-study", "sess", "id", 3, "7i", 0.7, truth, result)
    s = shot_of(o, compare_record(o), profile="study", set_name="full-irons", seed=11)
    assert (s.set_name, s.profile, s.record, s.seed, s.distance_m) == (
        "full-irons",
        "study",
        3,
        11,
        0.7,
    )
    assert (s.tee_x_m, s.tee_y_m) == (0.03, -0.01)
    assert s.two_cameras and s.cameras == "a+b" and s.flags == "rival" and s.result == "partial"
    assert s.value("ball_speed_mps").error == pytest.approx(0.5)
    assert s.value("vla_deg").status == "estimated"
    assert s.value("hla_deg") == Value(-2.0, None, None, "none", None)
    assert s.inside_a("ball_speed_mps") and not s.inside_a("hla_deg")


# ---------------------------------------------------------------- the command


def test_the_command_runs_writes_the_tables_and_makes_the_report_again(tmp_path: Path) -> None:
    work, data, doc = tmp_path / "work", tmp_path / "data", tmp_path / "docs" / "v4.md"
    argv = [
        "run",
        "--work",
        str(work),
        "--data",
        str(data),
        "--doc",
        str(doc),
        "--size",
        "ci",
        "--set",
        "full-driver",
        "--count",
        "1",
        "--profile",
        "study",
        "--distance",
        "0.5,0.7",
        "--jobs",
        "2",
    ]
    assert cli.main(argv) == 0
    shots = read_shots_csv((data / "shots.csv").read_text(encoding="utf-8"))
    assert [(s.distance_m, s.set_name, s.record) for s in shots] == [
        (0.5, "full-driver", 1),
        (0.7, "full-driver", 1),
    ]
    meta = json.loads((data / "run.json").read_text(encoding="utf-8"))
    assert meta["part"] == "ci" and meta["image_size"] == "320 x 200"
    assert (meta["complete"], meta["sessions_done"], meta["sessions_total"]) == (True, 2, 2)
    assert meta["time_s"]["render"] == meta["time_s"]["render_in_run"] > 0
    assert meta["sets"]["full-driver"]["seed"] == 72001
    assert len(meta["sets"]["full-driver"]["session_seeds"]) == 2
    assert meta["versions"] and meta["versions"][0]["shots"] == 2
    assert (data / "cells.csv").read_text(encoding="utf-8").startswith("profile,distance_m,set")
    first = doc.read_text(encoding="utf-8")
    assert "[`../data/`](../data/)" in first
    # The report again from the tables: the same bytes.
    doc.unlink()
    assert cli.main(["report", "--data", str(data), "--doc", str(doc)]) == 0
    assert doc.read_text(encoding="utf-8") == first
    # The index has the sessions: a second run does not make them again.
    index = json.loads((work / "sets.json").read_text(encoding="utf-8"))["sessions"]
    assert len(index) == 2
    stamp = {k: v["folder"] for k, v in index.items()}
    assert cli.main([*argv[:-2], "--jobs", "1"]) == 0
    index = json.loads((work / "sets.json").read_text(encoding="utf-8"))["sessions"]
    assert {k: v["folder"] for k, v in index.items()} == stamp
    assert read_shots_csv((data / "shots.csv").read_text(encoding="utf-8")) == shots
    # The render time of the run that made the sessions stays in the report (F10).
    again = json.loads((data / "run.json").read_text(encoding="utf-8"))["time_s"]
    assert again["render_in_run"] == 0
    assert again["render"] == pytest.approx(meta["time_s"]["render"], abs=0.2)
    # The check command reads the part of run.json; the code only gives 0 or 1.
    assert cli.main(["check", "--data", str(data)]) in (0, 1)


def _small_run(tmp_path: Path, *, sets: str, count: int, jobs: int) -> list[str]:
    return [
        "run",
        "--work",
        str(tmp_path / "work"),
        "--data",
        str(tmp_path / "data"),
        "--size",
        "ci",
        "--set",
        sets,
        "--count",
        str(count),
        "--profile",
        "study",
        "--distance",
        "0.5,0.7",
        "--jobs",
        str(jobs),
    ]


def test_a_run_with_more_processes_does_not_open_the_index_in_the_processes(
    tmp_path: Path,
) -> None:
    # F1 of the review of pull request #229: on Windows the main process could not replace
    # sets.json while a process of the pool read it ([WinError 5]). Now only the main process
    # reads the index (one time) and writes it.
    argv = _small_run(tmp_path, sets="full-driver,full-wedges", count=1, jobs=3)
    assert cli.main(argv) == 0
    shots = read_shots_csv((tmp_path / "data" / "shots.csv").read_text(encoding="utf-8"))
    assert len(shots) == 4
    index = json.loads((tmp_path / "work" / "sets.json").read_text(encoding="utf-8"))["sessions"]
    assert len(index) == 4
    # A session in a process does not read the index: a broken index file does not stop it.
    (tmp_path / "work" / "sets.json").write_text("not JSON", encoding="utf-8")
    key, entry = next(iter(index.items()))
    r = cli.one_session(
        str(tmp_path / "work"),
        entry["set"],
        "study",
        entry["distance_m"],
        1,
        "ci",
        entry,
    )
    assert r["key"] == key and r["entry"] is None and r["render_s"] == 0
    assert r["made_s"] == entry["seconds"] and len(r["shots"]) == 1


def test_the_index_gives_a_session_again_only_with_the_same_count_and_spec(
    tmp_path: Path,
) -> None:
    # F2 of the review of pull request #229.
    assert cli.main(_small_run(tmp_path, sets="full-driver", count=1, jobs=1)) == 0
    work = tmp_path / "work"
    first = json.loads((work / "sets.json").read_text(encoding="utf-8"))["sessions"]
    assert all(e["count"] == 1 for e in first.values())
    # Another count: new sessions, in other folders; the sessions of count 1 stay.
    assert cli.main(_small_run(tmp_path, sets="full-driver", count=2, jobs=1)) == 0
    shots = read_shots_csv((tmp_path / "data" / "shots.csv").read_text(encoding="utf-8"))
    assert len(shots) == 4
    second = json.loads((work / "sets.json").read_text(encoding="utf-8"))["sessions"]
    assert all(e["count"] == 2 for e in second.values())
    assert all((work / e["folder"]).is_dir() for e in first.values())
    assert {e["folder"] for e in first.values()}.isdisjoint(e["folder"] for e in second.values())
    # usable_entry: the size, the count and the spec hash must agree.
    job = cli._job("full-driver", "study", 0.5, 2, "ci")
    entry = second[job.key]
    assert cli.usable_entry(work, job, entry) == entry
    assert cli.usable_entry(work, job, {**entry, "count": 1}) is None
    assert cli.usable_entry(work, job, {**entry, "size": "full"}) is None
    assert cli.usable_entry(work, job, {**entry, "spec": "0" * 64}) is None
    assert cli.usable_entry(work, job, {**entry, "folder": "missing"}) is None


def test_a_stopped_run_keeps_the_tables_of_its_sessions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # F4 of the review of pull request #229: the tables are written after each session.
    real = cli.one_session
    calls = []

    def stop_at_the_second(*args: object) -> dict:
        calls.append(args)
        if len(calls) == 2:
            raise OSError("stopped")
        return real(*args)  # type: ignore[arg-type]

    monkeypatch.setattr(cli, "one_session", stop_at_the_second)
    assert cli.main(_small_run(tmp_path, sets="full-driver", count=1, jobs=1)) == 1
    data = tmp_path / "data"
    assert len(read_shots_csv((data / "shots.csv").read_text(encoding="utf-8"))) == 1
    meta = json.loads((data / "run.json").read_text(encoding="utf-8"))
    assert (meta["complete"], meta["sessions_done"], meta["sessions_total"]) == (False, 1, 2)


def test_the_command_refuses_bad_arguments(tmp_path: Path) -> None:
    base = ["run", "--work", str(tmp_path / "w"), "--data", str(tmp_path / "d")]
    assert cli.main([*base, "--set", "no-such-set"]) == 2
    assert cli.main([*base, "--profile", "nothing"]) == 2
    assert cli.main([*base, "--jobs", "0"]) == 2
    assert cli.main(["check", "--data", str(tmp_path / "missing")]) == 1
