"""The benchmark of Vision 8 (task V8-T4, issue #105): the spin sets, the ball label of a
synthetic marked ball, the rows and the check of ``flopshot.benchmark.vision8``, and the command
``flopshot-benchmark-v8`` on one shot.

- The spin sets are not in ``SETS`` (the manifest and the hashes of the other sets do not
  change). The two spin sets have the same shot data and the same orientation of each ball at
  rest, and differ by the placement error of the dots and by the image noise (the session seeds
  come from the set seeds). Each ball (its placement error) is the same at 0.5 m and at 0.7 m:
  52 different balls in ``spin-placed``, not 104. ``flopshot-synth sets`` knows the spin sets
  (``--list``, ``--verify``) and does not put them into the manifest of the package.
- ``placed_pattern``: the nominal dots without a placement error, and a placement error of the
  stated size.
- A marked ball gets the ball label ``marked`` (``labels.json`` and ``notes.ball``).
- The errors, the readings and the rules of the check, with shots made by hand, also on empty
  and partial data (rule 0) and with values that are not finite numbers.
- The CSV files give the same rows; the report has the sections.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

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


def _part(part: str) -> tuple[list[Shot], list[Image]]:
    """All the shots of a part (each with a good measured spin) and 3 good images of each
    camera of each shot set and distance."""
    shots = [
        _shot(set=name, distance_m=d, record=k)
        for name, n in vision8.part_counts(part).items()
        for d in vision8.DISTANCES_M
        for k in range(1, n + 1)
    ]
    images = [
        _image(set=name, distance_m=d, camera=c, error_deg=1.0 + 0.1 * k)
        for name in vision8.part_counts(part)
        for d in vision8.DISTANCES_M
        for c in "ab"
        for k in range(3)
    ]
    return shots, images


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


def test_a_session_with_mixed_ball_labels_keeps_the_ball_normal(tmp_path: Path) -> None:
    """``notes.ball`` of the session is the ball label of the records only when all records
    have the same label: a marked and a plain record give ``normal``."""
    from flopshot.storage.reader import read_session, read_shot
    from flopshot.synth.session import write_session

    (job,) = jobs(sets=["spin-placed"], profiles=["measured"], distances=[0.7], count=2, scale=0.25)
    spec = job.spec()
    items = (spec.items[0], replace(spec.items[1], ball="normal"))
    session = write_session(replace(spec, items=items), tmp_path)
    data = read_session(session.folder)
    assert data.info.notes.ball == "normal"
    labels = [read_shot(r.path).labels.ball for r in data.records]
    assert labels == ["marked", "normal"]


def test_flopshot_synth_sets_knows_the_spin_sets(tmp_path: Path, capsys) -> None:
    """``--list`` and the help show the spin sets; ``--verify`` of a folder with a spin session
    passes with a clear line; ``--write-manifest`` does not put a spin set into the manifest
    (finding 4 of the review of #304)."""
    from flopshot.synth.cli import main as synth_main
    from flopshot.synth.sets.manifest import MANIFEST_PATH, load_manifest, update_manifest

    assert synth_main(["sets", "--list"]) == 0
    out = capsys.readouterr().out
    assert "spin-placed: seed 72111" in out and "spin-nominal: seed 72110" in out
    with pytest.raises(SystemExit):
        synth_main(["sets", "--help"])
    assert "spin-placed" in capsys.readouterr().out
    manifest = tmp_path / "manifest.json"
    manifest.write_bytes(MANIFEST_PATH.read_bytes())
    sets = tmp_path / "sets"
    args = ["sets", str(sets), "--set", "spin-placed", "--count", "1", "--scale", "0.25"]
    args += ["--distance", "0.7", "--profile", "measured", "--workers", "1"]
    assert synth_main([*args, "--write-manifest", "--manifest", str(manifest)]) == 0
    assert "not put into the manifest" in capsys.readouterr().out
    assert manifest.read_bytes() == MANIFEST_PATH.read_bytes()
    assert synth_main(["sets", str(sets), "--verify", "--manifest", str(manifest)]) == 0
    out = capsys.readouterr().out
    assert "a spin set of Vision 8, not in the manifest" in out and "1 of 1 sessions pass" in out
    # update_manifest itself drops an entry of a spin set.
    (job,) = jobs(sets=["spin-placed"], profiles=["measured"], distances=[0.7], count=1)
    new = update_manifest(manifest, {job.key: {"platform": "x", "spec": "y"}})
    assert not any("spin-" in k for k in new["sessions"])
    assert not set(SPIN_SETS) & set(new["sets"])
    assert load_manifest(manifest)["sessions"].keys() == load_manifest()["sessions"].keys()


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
    good, imgs = _part("full")
    assert len(good) == 4 * 52
    lines = check(good, imgs, "full", complete=True)
    assert all(line.ok for line in lines)
    assert {line.rule for line in lines} == {0, 1, 2, 3, 4}

    def rule(shots, images, n, part="full", complete=True):
        return [line.ok for line in check(shots, images, part, complete=complete) if line.rule == n]

    # Rule 1: one measured value outside, also at exactly the limit.
    bad = [*good[1:], replace(good[0], rate_rpm=7000.0)]
    assert rule(bad, imgs, 1) == [False]
    assert rule([*good[1:], replace(good[0], rate_rpm=6600.0)], imgs, 1) == [False]
    # Shots of the nominal set do not count for the rules 1 to 4.
    nom = [replace(s, rate_rpm=7000.0) if s.set == "spin-nominal" else s for s in good]
    assert all(line.ok for line in check(nom, imgs, "full", complete=True))
    # Rule 3 of the full part: 85 of 100 of the shots with a measured spin.
    few = [
        replace(s, method="model", reason="no_images")
        if s.record <= 8 and s.distance_m == 0.5 and s.set == "spin-placed"
        else s
        for s in good
    ]
    assert rule(few, imgs, 3) == [False, True]
    # Rule 3 of the ci part: the count of reading (a).
    ci, ci_imgs = _part("ci")
    assert rule(ci, ci_imgs, 3, "ci") == [True]
    two_bad = [replace(s, rate_rpm=7000.0) if s.record == 1 else s for s in ci]
    assert rule(two_bad, ci_imgs, 3, "ci") == [False]
    # Rule 4: one image above 5 degrees.
    worse = [*imgs, _image(error_deg=5.5)]
    assert rule(good, worse, 4) == [False, True, True, True]


def test_the_check_on_empty_and_partial_data() -> None:
    """Rule 0 (finding 1 of the review of #304): a partial or empty run does not pass."""
    good, imgs = _part("full")
    ci, ci_imgs = _part("ci")

    def ok(shots, images, part="full", complete=True) -> bool:
        return all(line.ok for line in check(shots, images, part, complete=complete))

    def rule0(shots, part="full", complete=True) -> bool:
        lines = check(shots, imgs, part, complete=complete)
        return next(line for line in lines if line.rule == 0).ok

    assert ok(good, imgs) and ok(ci, ci_imgs, "ci")
    # Empty data.
    assert not ok([], [])
    assert not ok([], [], "ci")
    lines = check([], [], "full", complete=True)
    assert not next(line for line in lines if line.rule == 1).ok
    assert [line.ok for line in lines if line.rule == 4] == [False] * 4
    # One distance missing.
    assert not rule0([s for s in good if s.distance_m != 0.7])
    # 3 shots only of each set and distance (--count 3).
    assert not rule0([s for s in good if s.record <= 3])
    # No rows of spin-placed (--set spin-nominal), and no rows of spin-nominal.
    assert not rule0([s for s in good if s.set != "spin-placed"])
    assert not ok([s for s in good if s.set != "spin-placed"], imgs)
    assert not rule0([s for s in good if s.set != "spin-nominal"])
    # A shot that is not in the part, or the same record two times.
    assert not rule0([*good, _shot(record=53)])
    assert not rule0([*good[1:], good[1]])
    # No image of camera B: rule 4 fails for camera B.
    no_b = [i for i in imgs if i.camera != "b"]
    r4 = {
        line.text.split(":")[0]: line.ok
        for line in check(good, no_b, "full", complete=True)
        if line.rule == 4
    }
    assert r4 == {
        "0.5 m camera A": True,
        "0.5 m camera B": False,
        "0.7 m camera A": True,
        "0.7 m camera B": False,
    }
    # Images of camera B without an orientation (all with a reason): the same.
    no_orient = [
        replace(i, error_deg=None, reason="saturated") if i.camera == "b" else i for i in imgs
    ]
    assert not ok(good, no_orient)
    # 11 of 12 records of the part ci.
    assert not rule0(ci[1:], "ci")
    assert not ok(ci[1:], ci_imgs, "ci")
    # The run is not complete.
    assert not rule0(good, complete=False)
    with pytest.raises(ValueError):
        check(good, imgs, "other", complete=True)


def test_a_value_that_is_not_finite_is_outside() -> None:
    """Finding 7 of the review of #304: a ``nan`` (a CSV file edited by hand) is outside."""
    nan = float("nan")
    assert _shot(rate_rpm=nan).outside and not _shot(rate_rpm=nan).inside_a
    assert _shot(axis_deg=nan).outside
    assert _shot(truth_rate_rpm=nan).outside
    assert _shot(axis_deg=float("inf")).outside
    good, imgs = _part("full")
    bad = [replace(good[0], rate_rpm=nan), *good[1:]]
    assert not all(line.ok for line in check(bad, imgs, "full", complete=True))
    nan_img = [replace(imgs[0], error_deg=nan), *imgs[1:]]
    assert not all(line.ok for line in check(good, nan_img, "full", complete=True))
    # Through the CSV file.
    text = vision8.shots_csv([good[0]]).replace("6060.0", "nan")
    (row,) = vision8.read_shots_csv(text)
    assert row.outside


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


def test_the_plain_time_in_the_csv_and_data_without_it() -> None:
    """Issue #306: ``plain_time_s`` goes through the CSV file; a file of an earlier version
    (without the column) gives ``None``."""
    shots = [_shot(plain_time_s=1.2), _shot(record=2)]
    assert vision8.read_shots_csv(vision8.shots_csv(shots)) == shots
    old = vision8.shots_csv([_shot()]).splitlines()
    head = old[0].split(",")
    k = head.index("plain_time_s")
    rows = [",".join(c for i, c in enumerate(r.split(",")) if i != k) for r in old]
    (back,) = vision8.read_shots_csv("\n".join(rows) + "\n")
    assert back.plain_time_s is None and back.time_s == 1.5


def test_the_report_gives_the_time_of_the_marked_and_of_the_plain_ball() -> None:
    """Issue #306: section 6 gives the marked time, the plain time of the same records, the
    ratio of the medians, the difference, and the first shot of the process. The time is not a
    rule: a time above 2 s does not change the result of the check."""
    shots, images = _part("ci")
    shots = [replace(s, time_s=1.5, plain_time_s=1.0) for s in shots]
    shots[0] = replace(shots[0], time_s=2.5, plain_time_s=2.1)
    meta = {
        "part": "ci",
        "jobs": 1,
        "complete": True,
        "first_shots": [
            {
                "set": "spin-placed",
                "distance_m": 0.5,
                "record": 1,
                "first_s": 1.61,
                "again_s": 1.52,
            }
        ],
    }
    text = vision8.markdown(shots, images, meta, data_folder="d")
    six = text.split("## 6.")[1].split("## 7.")[0]
    assert "| Marked median (s) |" in six and "| Ratio |" in six
    row = next(r for r in six.splitlines() if r.startswith("| `measured` | `spin-placed` | 0.5 m"))
    cells = [c.strip() for c in row.strip("|").split("|")]
    # Profile, set, distance, shots, marked median / 90 % / largest / above 2 s, plain median /
    # largest / above 2 s, ratio, difference.
    assert cells[4] == "1.50" and cells[6] == "2.50" and cells[7] == "1"
    assert cells[8] == "1.00" and cells[9] == "2.10" and cells[10] == "1"
    assert cells[11] == "1.50" and cells[12] == "0.50 / 0.50"
    assert "`spin-placed` 0.5 m record 1: 1.61 s, again 1.52 s" in six
    assert "**The check of the targets (ci): pass.**" in text
    # Data of an earlier version: no plain time, no first shot.
    old = [replace(s, plain_time_s=None) for s in shots]
    six = vision8.markdown(old, images, {**meta, "first_shots": []}, data_folder="d")
    six = six.split("## 6.")[1].split("## 7.")[0]
    row = next(r for r in six.splitlines() if r.startswith("| `measured` | `spin-placed` | 0.5 m"))
    assert [c.strip() for c in row.strip("|").split("|")][8:] == ["-", "-", "-", "-", "- / -"]
    assert "not measured" in six


def test_the_share_of_the_status_measured() -> None:
    """Issue #307: section 4 gives for each profile, set and distance the measured spins whose
    two values have the status ``measured``, and the flags of the other measured spins."""
    shots, images = _part("ci")
    assert all(s.status_measured for s in shots)
    shots[0] = replace(shots[0], rate_status="estimated", spin_flags="spin_few_flashes")
    shots[1] = replace(shots[1], axis_status="estimated", axis_deg=170.0, truth_axis_deg=170.0)
    shots[2] = replace(shots[2], method="model", reason="no_images")
    assert not shots[0].status_measured and not shots[1].status_measured
    assert not shots[2].status_measured
    meta = {"part": "ci", "jobs": 1, "complete": True}
    text = vision8.markdown(shots, images, meta, data_folder="d")
    four = text.split("## 4.")[1].split("## 5.")[0]
    row = next(r for r in four.splitlines() if r.startswith("| `measured` | `spin-placed` | 0.5 m"))
    cells = [c.strip() for c in row.strip("|").split("|")]
    # 6 shots, 1 without a measured spin, 3 of 5 measured spins with the status measured.
    assert cells[3:5] == ["6", "1"]
    assert cells[6] == "**3 of 5 (60 %)**"
    assert cells[7] == "spin_few_flashes 1, top spin 1"
    cell = next(c for c in vision8.cell_rows(shots) if c.group == "all" and c.distance_m == 0.5)
    assert (cell.profile, cell.measured_spin, cell.status_measured) == ("measured", 5, 3)
    assert "have the status `measured`" in four


def test_the_profiles_are_reported_and_the_check_stays_on_measured() -> None:
    """Issue #310: the part ``profiles`` has the rows of each profile (rule 0); the rules 1 to
    4 use the profile ``measured`` only; section 8 gives the result of each profile."""
    assert vision8.PARTS["profiles"].profiles == vision8.ALL_PROFILES
    assert vision8.ALL_PROFILES[0] == vision8.CHECK_PROFILE == "measured"
    assert vision8.PARTS["ci"].profiles == vision8.PARTS["full"].profiles == ("measured",)
    good, imgs = _part("full")
    shots = [replace(s, profile=p) for p in vision8.ALL_PROFILES for s in good]
    images = [replace(i, profile=p) for p in vision8.ALL_PROFILES for i in imgs]
    assert all(line.ok for line in check(shots, images, "profiles", complete=True))
    # The part full with the rows of more profiles: rule 0 fails (other shots).
    assert not all(line.ok for line in check(shots, images, "full", complete=True))
    # One profile missing: rule 0 fails.
    some = [s for s in shots if s.profile != "default"]
    assert not all(line.ok for line in check(some, images, "profiles", complete=True))
    # A bad value of another profile does not change the check; it shows in section 8.
    bad = [replace(s, rate_rpm=7000.0) if s.profile == "default" else s for s in shots]
    assert all(line.ok for line in check(bad, images, "profiles", complete=True))
    assert not all(
        line.ok for line in check(bad, images, "profiles", complete=True, profile="default")
    )
    # The images of the other profiles do not count for rule 4 of the profile measured.
    worse = [*images, _image(profile="study", error_deg=9.0)]
    assert all(line.ok for line in check(shots, worse, "profiles", complete=True))
    meta = {"part": "profiles", "jobs": 1, "complete": True}
    text = vision8.markdown(bad, images, meta, data_folder="d")
    assert "**The check of the targets (profiles): pass.**" in text
    eight = text.split("## 8. The profiles")[1]
    lines = {r.split("|")[1].strip(): r for r in eight.splitlines() if r.startswith("| `")}
    assert set(lines) == {f"`{p}`" for p in vision8.ALL_PROFILES}
    assert lines["`measured`"].rstrip(" |").endswith("pass")
    assert "fail: rule 1" in lines["`default`"]
    assert "3 x 1500 us, 1 before the impact" in lines["`default`"]
    seven = text.split("## 7.")[1].split("## 8.")[0]
    assert "8 x 1750 us, 2 before the impact" in seven and "7 x 2000 us" in seven


def test_the_turns_of_each_profile() -> None:
    """Issue #310: section 7 gives the candidates of the number of turns and the shots where
    the spin model did not select the best fit, for each profile."""
    shots, images = _part("ci")
    shots[0] = replace(
        shots[0],
        turns_candidates=2,
        turns_disagree=True,
        turns_by_data_rpm=9000.0,
        rate_rpm=6060.0,
    )
    shots[1] = replace(shots[1], turns_candidates=2, rate_rpm=9000.0)
    other = [replace(s, profile="measured-7") for s in shots[:2]]
    meta = {"part": "ci", "jobs": 1, "complete": True}
    text = vision8.markdown([*shots, *other], images, meta, data_folder="d")
    seven = text.split("## 7.")[1].split("## 8.")[0]
    row = next(r for r in seven.splitlines() if r.startswith("| `measured` |"))
    cells = [c.strip() for c in row.strip("|").split("|")]
    assert cells[2] == "12" and cells[3] == "1: 10, 2: 2" and cells[4] == "1"
    assert "best fit 9000 RPM" in cells[5] and cells[6] == "1"
    assert any(r.startswith("| `measured-7` |") for r in seven.splitlines())


def test_csv_data_of_an_earlier_version_get_the_defaults() -> None:
    """The CSV files of #305 and #306 have no column ``profile`` in ``images.csv`` and no
    columns ``flashes_used``, ``spin_flags`` and ``turns_by_data_rpm``: the defaults."""
    text = vision8.images_csv([_image()])
    head = text.splitlines()[0].split(",")
    k = head.index("profile")
    old = "\n".join(
        ",".join(c for i, c in enumerate(r.split(",")) if i != k) for r in text.splitlines()
    )
    (img,) = vision8.read_images_csv(old + "\n")
    assert img.profile == "measured"
    shots = [_shot(flashes_used=6, spin_flags="saturated", turns_by_data_rpm=6100.0)]
    assert vision8.read_shots_csv(vision8.shots_csv(shots)) == shots


@dataclass(frozen=True)
class _Input:
    """The two fields of ``AnalysisInput`` that ``analyse_session`` uses."""

    labels: Any
    path: Path


def test_analyse_session_times_the_record_also_as_a_plain_ball(tmp_path, monkeypatch) -> None:
    """Issue #306: each record is analysed as it is (marked) and with the ball label ``normal``.
    The order changes for each record in turn (even index: marked first; odd index: plain
    first), and the result of the shot is always the result of the marked analysis. Before the
    first shot of the process, its record is analysed one time as a plain ball (not timed); the
    first shot of the process is analysed again at the end of its session."""
    import types

    import flopshot.analysis as analysis
    import flopshot.storage.reader as reader
    from flopshot.storage.model import Labels

    refs = []
    for k in (1, 2, 3):
        folder = tmp_path / f"r{k}"
        folder.mkdir()
        truth = {"shot": {"spin_rate_rpm": 6000.0, "spin_axis_deg": 1.0}}
        (folder / "truth.json").write_text(json.dumps(truth), encoding="utf-8")
        refs.append(types.SimpleNamespace(path=folder, number=k))
    monkeypatch.setattr(reader, "read_session", lambda _f: types.SimpleNamespace(records=refs))
    monkeypatch.setattr(
        reader,
        "read_shot",
        lambda p, load_images: types.SimpleNamespace(
            labels=Labels(club="7i", ball="marked"), path=p
        ),
    )
    monkeypatch.setattr(
        analysis, "record_input", lambda _d, path, rec, _p: _Input(rec.labels, path)
    )
    seen = []

    def fake(inp):
        seen.append((inp.path.name, inp.labels.ball))
        # The marked analysis measures the spin, the plain analysis gives the model spin.
        method = "pattern" if inp.labels.ball == "marked" else "model"
        value = types.SimpleNamespace(method=method, value=6000.0, uncertainty=None, status="ok")
        q = types.SimpleNamespace(
            result="ok", values={"spin_rate_rpm": value, "spin_axis_deg": value}
        )
        return types.SimpleNamespace(quality=q, spin_measurement=None)

    monkeypatch.setattr(analysis, "analyse_record", fake)
    monkeypatch.setattr(vision8, "warm_up", lambda: None)
    monkeypatch.setattr(vision8, "first_shot", None)
    monkeypatch.setattr(vision8, "_shots_in_process", 0)
    shots, _images = vision8.analyse_session(
        tmp_path, set_name="spin-placed", profile="measured", distance_m=0.5, session_seed=1
    )
    assert seen == [
        ("r1", "normal"),  # not timed: the first-call costs of a plain ball
        ("r1", "marked"),
        ("r1", "normal"),
        ("r2", "normal"),  # an odd index: the plain shot first
        ("r2", "marked"),
        ("r3", "marked"),
        ("r3", "normal"),
        ("r1", "marked"),  # the first shot again
    ]
    assert all(s.plain_time_s is not None and s.plain_time_s >= 0.0 for s in shots)
    # The kept result is the marked result in the two orders.
    assert [s.method for s in shots] == ["pattern", "pattern", "pattern"]
    assert vision8.first_shot is not None and vision8.first_shot["record"] == 1
    assert {"first_s", "again_s"} <= set(vision8.first_shot)
    # A second session of the same process: no other first shot.
    seen.clear()
    vision8.analyse_session(
        tmp_path, set_name="spin-placed", profile="measured", distance_m=0.7, session_seed=2
    )
    assert seen == [
        ("r1", "marked"),
        ("r1", "normal"),
        ("r2", "normal"),
        ("r2", "marked"),
        ("r3", "marked"),
        ("r3", "normal"),
    ]
    assert vision8.first_shot["distance_m"] == 0.5


def test_the_report_has_the_sections_and_the_result() -> None:
    shots, images = _part("ci")
    shots[5] = replace(shots[5], method="model", reason="no_images", image_reasons="touches:8")
    images.append(_image(camera="b", reason="touches", error_deg=None))
    meta = {
        "part": "ci",
        "analysis_versions": ["0.9.0"],
        "jobs": 1,
        "distances_m": [0.5, 0.7],
        "profiles": ["measured"],
        "sets": {"spin-placed": {"seed": 72111, "session_seeds": [1]}},
        "time_s": {"wall": 1.0, "render": 1.0, "render_in_run": 1.0, "analysis": 1.0},
        "load": "none",
        "complete": True,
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
    assert "record 6 7i no_images (touches:8)" in text
    assert "**The check of the targets (ci): pass.**" in text
    assert "on 1 process (render" in text and "1 processes" not in text
    assert "the limit or more" in text and "only a part of the limit" in text
    # A run of a part of the shots (for example --count 1) does not write "pass".
    part = vision8.markdown([s for s in shots if s.record == 1], images, meta, data_folder="d")
    assert "**The check of the targets (ci): fail.**" in part
    assert "FAIL rule 0" in part
    # A run that is not complete does not write "pass".
    open_run = vision8.markdown(shots, images, {**meta, "complete": False}, data_folder="d")
    assert "**The check of the targets (ci): fail.**" in open_run


def test_the_command_reports_and_checks_the_data_tables(tmp_path: Path, capsys) -> None:
    shots, images = _part("ci")
    meta = {"part": "ci", "analysis_versions": ["0.9.0"], "jobs": 1, "time_s": {}, "complete": True}
    vision8.write_data(tmp_path / "data", shots, images, meta)
    assert cli.main(["check", "--data", str(tmp_path / "data")]) == 0
    assert "Check of the targets (ci): pass" in capsys.readouterr().out
    doc = tmp_path / "report.md"
    assert cli.main(["report", "--data", str(tmp_path / "data"), "--doc", str(doc)]) == 0
    assert "(data/)" in doc.read_text(encoding="utf-8")
    assert "## 9. Notes" not in doc.read_text(encoding="utf-8")
    (tmp_path / "data" / vision8.NOTES_FILE).write_text("A text of a person.", encoding="utf-8")
    assert cli.main(["report", "--data", str(tmp_path / "data"), "--doc", str(doc)]) == 0
    text = doc.read_text(encoding="utf-8")
    assert "## 9. Notes" in text and text.rstrip().endswith("A text of a person.")
    assert (tmp_path / "data" / "cells.csv").is_file()
    bad = [*shots[1:], _shot(record=1, axis_deg=9.0)]
    vision8.write_data(tmp_path / "data", bad, images, meta)
    assert cli.main(["check", "--data", str(tmp_path / "data")]) == 1
    # A partial run: 11 of 12 shots, or a run that is not complete.
    vision8.write_data(tmp_path / "data", shots[1:], images, meta)
    assert cli.main(["check", "--data", str(tmp_path / "data")]) == 1
    vision8.write_data(tmp_path / "data", shots, images, {**meta, "complete": False})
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
