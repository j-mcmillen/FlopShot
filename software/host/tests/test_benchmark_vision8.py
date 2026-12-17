"""The benchmark of Vision 8 (task V8-T4, issue #105): the spin sets, the ball label of a
synthetic marked ball, the rows and the check of ``flopshot.benchmark.vision8``, and the command
``flopshot-benchmark-v8`` on one shot.

- The spin sets are not in ``SETS`` (the manifest and the hashes of the other sets do not
  change); the two spin sets have the same shots and balls, only the placement error differs.
- ``placed_pattern``: the nominal dots without a placement error, and a placement error of the
  stated size.
- A marked ball gets the ball label ``marked`` (``labels.json`` and ``notes.ball``).
- The errors, the readings and the rules of the check, with shots made by hand.
- The CSV files give the same rows; the report has the sections.
"""

from __future__ import annotations

import json
import math
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from flopshot.benchmark import vision8
from flopshot.benchmark import vision8_cli as cli
from flopshot.benchmark.vision8 import Image, Shot, check
from flopshot.synth.objects.marked import candidate_pattern, placed_pattern
from flopshot.synth.sets import SETS, jobs
from flopshot.synth.sets.plan import (
    LOW_DRIVER_SPIN_RPM,
    SPIN_CLUBS,
    SPIN_SETS,
    plan_set,
    set_def,
)


def _shot(**kw: object) -> Shot:
    base = dict(
        profile="measured",
        set="spin-placed",
        distance_m=0.5,
        session_seed=1,
        record=1,
        club="7i",
        group="irons",
        truth_rate_rpm=6000.0,
        truth_axis_deg=2.0,
        result="ok",
        method="pattern",
        reason="",
        rate_rpm=6060.0,
        rate_sigma_rpm=60.0,
        rate_status="measured",
        axis_deg=2.5,
        axis_sigma_deg=0.5,
        axis_status="measured",
        images_used=14,
        image_reasons="",
        turns_candidates=1,
        turns_disagree=False,
        model_rate_rpm=6200.0,
        time_s=1.5,
    )
    base.update(kw)
    return Shot(**base)  # type: ignore[arg-type]


def _image(**kw: object) -> Image:
    base = dict(
        set="spin-placed",
        distance_m=0.5,
        record=1,
        camera="a",
        flash=3,
        search="local",
        reason="",
        error_deg=1.0,
    )
    base.update(kw)
    return Image(**base)  # type: ignore[arg-type]


# ---------------------------------------------------------------- the sets


def test_the_spin_sets_are_not_in_the_sets_of_the_manifest() -> None:
    assert set(SPIN_SETS) == {"spin-nominal", "spin-placed"}
    assert not set(SPIN_SETS) & set(SETS)
    assert set_def("spin-placed") is SPIN_SETS["spin-placed"]
    assert set_def("full-driver") is SETS["full-driver"]
    # A plain session has no key "marked": its specification (and its hash) does not change.
    plain = plan_set("full-driver", "ci")[0]
    assert "marked" not in plain.json()


def test_the_two_spin_sets_have_the_same_shots_and_balls() -> None:
    nominal = plan_set("spin-nominal", "full")[0]
    placed = plan_set("spin-placed", "full")[0]
    assert nominal.shots == placed.shots
    assert len(placed.shots) == 52
    assert (nominal.marked, placed.marked) == ("a1", "a1")
    assert (nominal.placement_deg, placed.placement_deg) == (0.0, 1.5)
    assert nominal.ball_seed == placed.ball_seed
    assert placed.json()["marked"] == {
        "pattern": "a1",
        "placement_deg": 1.5,
        "ball_seed": 721100000,
    }
    # The ci shots are the first full shots.
    assert plan_set("spin-placed", "ci")[0].shots == placed.shots[:6]


def test_each_club_group_and_the_low_driver_spin() -> None:
    shots = plan_set("spin-placed", "full")[0].shots
    assert [s.club for s in shots[: len(SPIN_CLUBS)]] == list(SPIN_CLUBS)
    for k, s in enumerate(shots):
        if k % len(SPIN_CLUBS) == 0:
            assert s.club == "DR"
            assert LOW_DRIVER_SPIN_RPM[0] <= s.spin_rate_rpm <= LOW_DRIVER_SPIN_RPM[1]
    groups = {vision8.group_of(s.club, s.spin_rate_rpm) for s in shots}
    assert groups == {"driver-low", "driver", "woods", "hybrids", "irons", "wedges"}
    assert max(s.spin_rate_rpm for s in shots if s.club in ("GW", "SW", "LW")) > 9000.0


def test_the_jobs_of_the_spin_sets_have_their_own_seeds() -> None:
    (a,) = jobs(sets=["spin-placed"], profiles=["measured"], distances=[0.5], count=6)
    (b,) = jobs(sets=["spin-nominal"], profiles=["measured"], distances=[0.5], count=6)
    assert a.seed // 10_000 == 72_111 and b.seed // 10_000 == 72_110
    with pytest.raises(ValueError, match="unknown sets"):
        jobs(sets=["spin-other"], count=1)


def test_the_placed_pattern() -> None:
    nominal = placed_pattern("a1", 5)
    placed = placed_pattern("a1", 5, 1.5)
    a1 = candidate_pattern("a1").dotset
    assert a1 is not None and nominal.dotset is not None and placed.dotset is not None
    assert np.array_equal(nominal.dotset.directions(), a1.directions())
    # The same orientation at rest for the same seed.
    assert np.array_equal(nominal.r0(), placed.r0())
    r = nominal.r0()
    assert np.allclose(r @ r.T, np.eye(3), atol=1e-12)
    assert not np.array_equal(placed_pattern("a1", 6).r0(), r)
    cos = np.clip(np.sum(placed.dotset.directions() * a1.directions(), axis=1), -1.0, 1.0)
    moved = np.degrees(np.arccos(cos))
    # A 2-D Gaussian of 1.5 degrees on each axis: the RMS of the angle is 1.5 x sqrt(2).
    assert 0.8 < math.sqrt(float(np.mean(moved**2))) / (1.5 * math.sqrt(2.0)) < 1.25
    with pytest.raises(ValueError):
        placed_pattern("a1", 5, -1.0)


def test_a_marked_ball_gets_the_ball_label_marked(tmp_path: Path) -> None:
    from flopshot.storage.reader import read_session, read_shot
    from flopshot.synth.sets import write_job

    (job,) = jobs(sets=["spin-placed"], profiles=["measured"], distances=[0.7], count=1, scale=0.25)
    session = write_job(job, tmp_path)
    data = read_session(session.folder)
    assert data.info.notes.ball == "marked"
    rec = read_shot(data.records[0].path)
    assert rec.labels.ball == "marked"
    truth = json.loads((Path(data.records[0].path) / "truth.json").read_text(encoding="utf-8"))
    assert "marked_ball" in truth["objects"]


# ---------------------------------------------------------------- rows and check


def test_the_errors_and_the_readings() -> None:
    s = _shot()
    assert s.rate_err_pct == pytest.approx(1.0)
    assert s.axis_err_deg == pytest.approx(0.5)
    assert s.inside_a and s.inside_b and not s.outside
    assert s.rate_z == pytest.approx(1.0) and s.axis_z == pytest.approx(1.0)
    assert not _shot(rate_status="estimated").inside_b
    assert _shot(rate_status="estimated").inside_a
    # The difference of two angles near +-180 degrees.
    assert _shot(truth_axis_deg=179.0, axis_deg=-179.0).axis_err_deg == pytest.approx(2.0)
    # Outside: an error of the limit or more, or no axis.
    assert _shot(rate_rpm=6600.0).outside
    assert _shot(axis_deg=5.0).outside
    assert _shot(axis_deg=None).outside
    # A shot without a measured spin is neither inside nor outside.
    m = _shot(method="model", reason="no_images", axis_deg=None)
    assert not m.measured_spin and not m.outside and not m.inside_a
    assert m.rate_err_pct is None


def test_the_check_of_the_rules() -> None:
    good = [_shot(record=k, distance_m=d) for d in (0.5, 0.7) for k in range(1, 21)]
    imgs = [
        _image(distance_m=d, camera=c, error_deg=1.0 + 0.1 * k)
        for d in (0.5, 0.7)
        for c in "ab"
        for k in range(20)
    ]
    lines = check(good, imgs, "full")
    assert all(line.ok for line in lines)
    assert {line.rule for line in lines} == {1, 2, 3, 4}
    # Rule 1: one measured value outside.
    bad = [*good[1:], _shot(record=1, rate_rpm=7000.0)]
    assert not next(line for line in check(bad, imgs, "full") if line.rule == 1).ok
    # Shots of the nominal set do not count.
    nom = [*good, _shot(set="spin-nominal", rate_rpm=7000.0)]
    assert all(line.ok for line in check(nom, imgs, "full"))
    # Rule 3 of the full part: 85 of 100 of the shots with a measured spin.
    few = [
        replace(s, method="model", reason="no_images")
        if s.record <= 4 and s.distance_m == 0.5
        else s
        for s in good
    ]
    r3 = [line for line in check(few, imgs, "full") if line.rule == 3]
    assert [line.ok for line in r3] == [False, True]
    # Rule 3 of the ci part: the count of reading (a).
    ci = good[:6] + good[20:26]
    assert next(line for line in check(ci, imgs, "ci") if line.rule == 3).ok
    assert not next(line for line in check(ci[:10], imgs, "ci") if line.rule == 3).ok
    # Rule 4: one image above 5 degrees.
    worse = [*imgs, _image(error_deg=5.5)]
    r4 = [line for line in check(good, worse, "full") if line.rule == 4]
    assert [line.ok for line in r4] == [False, True, True, True]


def test_the_csv_files_give_the_same_rows() -> None:
    shots = [
        _shot(),
        _shot(
            record=2,
            method="model",
            reason="no_fit",
            rate_rpm=None,
            axis_deg=None,
            model_rate_rpm=None,
            turns_disagree=True,
        ),
    ]
    images = [_image(), _image(reason="saturated", error_deg=None)]
    assert vision8.read_shots_csv(vision8.shots_csv(shots)) == shots
    assert vision8.read_images_csv(vision8.images_csv(images)) == images


def test_the_report_has_the_sections_and_the_result() -> None:
    shots = [_shot(record=k, distance_m=d) for d in (0.5, 0.7) for k in range(1, 7)]
    shots.append(_shot(set="spin-nominal", record=1))
    shots.append(_shot(record=9, method="model", reason="no_images", image_reasons="touches:8"))
    images = [_image(), _image(camera="b", reason="touches", error_deg=None)]
    meta = {
        "part": "ci",
        "analysis_versions": ["0.9.0"],
        "jobs": 1,
        "distances_m": [0.5, 0.7],
        "profiles": ["measured"],
        "sets": {"spin-placed": {"seed": 72111, "session_seeds": [1]}},
        "time_s": {"wall": 1.0, "render": 1.0, "render_in_run": 1.0, "analysis": 1.0},
        "load": "none",
    }
    text = vision8.markdown(shots, images, meta, data_folder="data")
    for head in (
        "## 1. The run",
        "## 2. The rule",
        "## 3. Errors",
        "## 4. Shots without",
        "## 5. Orientation",
        "## 6. Time",
        "## 7. Number of turns",
    ):
        assert head in text
    assert "record 9 7i no_images (touches:8)" in text
    assert "**The check of the targets (ci): pass.**" in text


def test_the_command_reports_and_checks_the_data_tables(tmp_path: Path, capsys) -> None:
    shots = [_shot(record=k, distance_m=d) for d in (0.5, 0.7) for k in range(1, 7)]
    images = [_image(distance_m=d, camera=c) for d in (0.5, 0.7) for c in "ab"]
    meta = {"part": "ci", "analysis_versions": ["0.9.0"], "jobs": 1, "time_s": {}}
    vision8.write_data(tmp_path / "data", shots, images, meta)
    assert cli.main(["check", "--data", str(tmp_path / "data")]) == 0
    assert "Check of the targets (ci): pass" in capsys.readouterr().out
    doc = tmp_path / "report.md"
    assert cli.main(["report", "--data", str(tmp_path / "data"), "--doc", str(doc)]) == 0
    assert "(data/)" in doc.read_text(encoding="utf-8")
    assert "## 8. Notes" not in doc.read_text(encoding="utf-8")
    (tmp_path / "data" / vision8.NOTES_FILE).write_text("A text of a person.", encoding="utf-8")
    assert cli.main(["report", "--data", str(tmp_path / "data"), "--doc", str(doc)]) == 0
    text = doc.read_text(encoding="utf-8")
    assert "## 8. Notes" in text and text.rstrip().endswith("A text of a person.")
    assert (tmp_path / "data" / "cells.csv").is_file()
    bad = [*shots[1:], _shot(record=1, axis_deg=9.0)]
    vision8.write_data(tmp_path / "data", bad, images, meta)
    assert cli.main(["check", "--data", str(tmp_path / "data")]) == 1
    assert cli.main(["check", "--data", str(tmp_path / "missing")]) == 1
    assert (
        cli.main(
            [
                "run",
                "--work",
                str(tmp_path / "w"),
                "--data",
                str(tmp_path / "d"),
                "--set",
                "full-driver",
            ]
        )
        == 2
    )
