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
- The true flash of an image (issue #305): by the circle and not by the orientation; rule 4
  compares with it; the shots with shifted flash numbers; images without a true flash or
  without an error; data without a true flash and mixed data; the two limits of rule 4.
- The CSV files give the same rows; the report has the sections.
"""

from __future__ import annotations

import json
import math
import types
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


# ---------------------------------------------------------------- the true flash (issue #305)

#: The turn of the ball of the made shot in one flash time (degrees).
TURN = 34.0


def _turn(deg: float) -> np.ndarray:
    a = math.radians(deg)
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, 0.0, s], [0.0, 1.0, 0.0], [-s, 0.0, c]])


def _truth() -> dict[str, Any]:
    """The truth of a made shot of 7 flashes: flashes 0 and 1 at rest, then steps of 90 px; the
    radius is 60 px. Camera b does not see flash 6."""

    def camera(k: int, y: float) -> dict[str, Any]:
        return {"x": 100.0 + 90.0 * max(k - 1, 0), "y": y, "r": 60.0, "visible": True}

    flashes = [
        {"flash": k, "at_rest": k < 2, "cameras": {"a": camera(k, 300.0), "b": camera(k, 420.0)}}
        for k in range(7)
    ]
    # As the real truth: the place of the ball out of the image, and "visible": false.
    flashes[6]["cameras"]["b"]["visible"] = False
    return {
        "shot": {"spin_rate_rpm": 6000.0, "spin_axis_deg": 1.0},
        "flashes": flashes,
        "objects": {
            "marked_ball": {
                "flashes": [{"flash": k, "R_unit_ball": _turn(TURN * k).tolist()} for k in range(7)]
            }
        },
    }


def test_the_true_flash_is_found_by_the_circle() -> None:
    truth = _truth()
    assert vision8.true_flash(truth, "a", 280.3, 300.4) == (3, pytest.approx(0.5))
    # More than 0.25 radii (15 px) from the nearest true circle.
    assert vision8.true_flash(truth, "a", 294.9, 300.0)[0] == 3
    assert vision8.true_flash(truth, "a", 295.1, 300.0) == (-1, pytest.approx(15.1))
    # The ball at rest is not a flash that can be told: all the flashes at rest are equal.
    assert vision8.true_flash(truth, "a", 100.0, 300.0)[0] == -1
    # A first moving image near the place at rest: the nearest of the two.
    truth["flashes"][2]["cameras"]["a"]["x"] = 110.0
    assert vision8.true_flash(truth, "a", 108.0, 300.0)[0] == 2
    assert vision8.true_flash(truth, "a", 102.0, 300.0)[0] == -1
    # The camera does not see flash 6 (with coordinates in the truth, or without them), or sees
    # no ball. Camera a sees flash 6 at the same place.
    assert vision8.true_flash(truth, "a", 550.0, 300.0)[0] == 6
    assert vision8.true_flash(truth, "b", 550.0, 420.0) == (-1, pytest.approx(90.0))
    truth["flashes"][6]["cameras"]["b"] = {"x": None, "y": None, "r": None, "visible": False}
    assert vision8.true_flash(truth, "b", 550.0, 420.0) == (-1, pytest.approx(90.0))
    assert vision8.true_flash(truth, "c", 280.0, 300.0) == (-1, None)
    assert vision8.true_flash({}, "a", 280.0, 300.0) == (-1, None)


def _slow(step_px: float) -> dict[str, Any]:
    """``_truth`` with another step of the ball between two flashes."""
    truth = _truth()
    for f in truth["flashes"]:
        for c in f["cameras"].values():
            c["x"] = 100.0 + step_px * max(f["flash"] - 1, 0)
    return truth


def test_no_true_flash_when_two_circles_are_near() -> None:
    """Finding 2 of the review of #495: the ball moves 18 px (0.3 radii) in one flash time and
    the circle of the detector is 10 px too far. The circle of the next flash is then the
    nearest one (8 px), and the true one is almost as near: no true flash."""
    assert vision8.TRUE_FLASH_SECOND_MIN_R == 2 * vision8.TRUE_FLASH_MAX_R == 0.5
    x4 = 100.0 + 3 * 18.0
    assert vision8.true_flash(_slow(18.0), "a", x4 + 10.0, 300.0) == (-1, pytest.approx(8.0))
    # Also with an exact circle: the other flash is less than 0.5 radii away.
    assert vision8.true_flash(_slow(18.0), "a", x4, 300.0) == (-1, pytest.approx(0.0))
    # The limit: the second circle 29.9 px and 30.1 px away (0.5 radii are 30 px).
    truth = _slow(40.0)
    assert vision8.true_flash(truth, "a", 220.0 + 10.1, 300.0) == (-1, pytest.approx(10.1))
    assert vision8.true_flash(truth, "a", 220.0 + 9.9, 300.0) == (4, pytest.approx(9.9))
    # A circle that the camera does not see does not count as the second one.
    truth["flashes"][5]["cameras"]["a"]["visible"] = False
    assert vision8.true_flash(truth, "a", 220.0 + 10.1, 300.0)[0] == 4


def _analyse(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    shift: int,
    *,
    off_px: float = 0.0,
    wrong_deg: float = 0.0,
    shift_b: int | None = None,
    truth: dict[str, Any] | None = None,
) -> tuple[list[Shot], list[Image]]:
    """``analyse_session`` on one made record: the images of the flashes 3, 4 and 5 of the two
    cameras with right orientations (``wrong_deg``: turned by an error) and the flash numbers
    moved by ``shift``; the image of camera b that shows flash 5 has a reason and no
    orientation. ``off_px``: the circle of the image of camera a that shows flash 4 is moved by
    this distance. ``shift_b``: another shift for camera b. ``truth``: another truth."""
    import flopshot.analysis as analysis
    import flopshot.storage.reader as reader
    from flopshot.storage.model import Labels

    folder = tmp_path / "r1"
    folder.mkdir(exist_ok=True)
    truth = truth or _truth()
    (folder / "truth.json").write_text(json.dumps(truth), encoding="utf-8")
    ref = types.SimpleNamespace(path=folder, number=1)
    rec = types.SimpleNamespace(labels=Labels(club="7i", ball="marked"))
    monkeypatch.setattr(reader, "read_session", lambda _f: types.SimpleNamespace(records=[ref]))
    monkeypatch.setattr(reader, "read_shot", lambda p, load_images: rec)
    monkeypatch.setattr(
        analysis, "record_input", lambda _d, path, rec, _p: _Input(rec.labels, path)
    )
    moving: dict[str, list[Any]] = {"a": [], "b": []}
    images = []
    for cam in "ab":
        given = shift_b if cam == "b" and shift_b is not None else shift
        for k in (3, 4, 5):
            c = truth["flashes"][k]["cameras"][cam]
            y = c["y"] + (off_px if (cam, k) == ("a", 4) else 0.0)
            obs = types.SimpleNamespace(x=c["x"] + 0.3, y=y, r=60.0)
            moving[cam].append(types.SimpleNamespace(flash=k + given, obs=obs))
            none = (cam, k) == ("b", 5)
            images.append(
                types.SimpleNamespace(
                    camera=cam,
                    flash=k + given,
                    search="local",
                    reason="saturated" if none else None,
                    R_unit_ball=None if none else _turn(TURN * k + 1.0 + wrong_deg),
                )
            )
    m = types.SimpleNamespace(
        images=images,
        reason=None,
        turns_candidates=1,
        turns_disagree=False,
        model_rate_rpm=6000.0,
        turns_by_data_rpm=6000.0,
    )
    value = types.SimpleNamespace(method="pattern", value=6000.0, uncertainty=60.0, status="ok")
    q = types.SimpleNamespace(result="ok", values={"spin_rate_rpm": value, "spin_axis_deg": value})
    res = types.SimpleNamespace(
        quality=q, spin_measurement=m, association=types.SimpleNamespace(moving=moving)
    )
    monkeypatch.setattr(analysis, "analyse_record", lambda _inp: res)
    monkeypatch.setattr(vision8, "warm_up", lambda: None)
    monkeypatch.setattr(vision8, "first_shot", None)
    monkeypatch.setattr(vision8, "_shots_in_process", 0)
    return vision8.analyse_session(
        tmp_path, set_name="spin-placed", profile="measured", distance_m=0.5, session_seed=1
    )


def _rule4(images: list[Image]) -> list[vision8.CheckLine]:
    """Rule 4 of the part ``ci``, the made images at 0.5 m and good images at 0.7 m."""
    shots, imgs = _known(*_part("ci"))
    far = [i for i in imgs if i.distance_m > 0.6]
    lines = check(shots, [*images, *far], "ci", complete=True)
    return [line for line in lines if line.rule == 4]


@pytest.mark.parametrize("shift", (-1, 0, 1))
def test_the_comparison_uses_the_flash_that_the_image_shows(tmp_path, monkeypatch, shift) -> None:
    """Right orientations (an error of 1 degree) with flash numbers moved by ``shift``: the
    error against the flash given is the turn of the ball, the error against the true flash is
    small, rule 4 passes and the shot is a shifted shot."""
    (shot,), images = _analyse(tmp_path, monkeypatch, shift)
    assert len(images) == 6
    for im in images:
        assert im.flash - im.flash_true == shift
        assert im.centre_px == pytest.approx(0.3)
        assert im.oriented is not bool(im.reason)
        assert not im.without_error(vision8.AGAINST_TRUE)
        if im.reason:
            assert im.error_deg is None and im.error_true_deg is None
        else:
            assert im.error_true_deg == pytest.approx(1.0, abs=1e-6)
            assert im.checked_error_deg(vision8.AGAINST_TRUE) == im.error_true_deg
            assert im.checked_error_deg(vision8.AGAINST_GIVEN) == im.error_deg
            assert im.error_deg == pytest.approx(abs(1.0 - shift * TURN), abs=1e-6)
    lines = _rule4(images)
    assert [line.ok for line in lines] == [True] * 4
    assert all("against the true flash" in line.text for line in lines)
    assert all(", 0 without a true flash, 0 with an orientation and" in x.text for x in lines)
    # The image without an orientation counts for the shifted shots.
    assert shot.images_true_flash == 6
    assert shot.flash_shifted is (shift != 0)
    assert shot.images_shifted == (6 if shift else 0)
    assert shot.flash_shift == (f"{shift:+d}:6" if shift else "")


def test_a_wrong_orientation_is_not_made_small(tmp_path, monkeypatch) -> None:
    """The orientation does not select the true flash: an orientation that is wrong by exactly
    the turn of one flash time, with the right flash numbers, has a large error and makes rule 4
    fail; the shot is not a shifted shot."""
    (shot,), images = _analyse(tmp_path, monkeypatch, 0, wrong_deg=TURN)
    errs = [i.checked_error_deg(vision8.AGAINST_TRUE) for i in images if not i.reason]
    assert errs == [pytest.approx(TURN + 1.0, abs=1e-6)] * 5
    assert [line.ok for line in _rule4(images)] == [False, False, True, True]
    assert shot.flash_shifted is False


def test_a_shift_does_not_hide_a_wrong_orientation(tmp_path, monkeypatch) -> None:
    """Finding 1 of the review of #495: flash numbers shifted by one and orientations that are
    wrong by the same turn. The error against the flash given is small, the error against the
    true flash is large: rule 4 uses the true flash and fails, not the smaller error."""
    (shot,), images = _analyse(tmp_path, monkeypatch, -1, wrong_deg=-TURN)
    used = [i for i in images if not i.reason]
    assert [i.error_deg for i in used] == [pytest.approx(1.0, abs=1e-6)] * 5
    assert [i.error_true_deg for i in used] == [pytest.approx(TURN - 1.0, abs=1e-6)] * 5
    assert [line.ok for line in _rule4(images)] == [False, False, True, True]
    assert shot.flash_shift == "-1:6"


def test_a_shot_with_only_some_shifted_images_is_shifted(tmp_path, monkeypatch) -> None:
    """The 3 images of camera b have a shifted number, the 3 images of camera a have not."""
    (shot,), images = _analyse(tmp_path, monkeypatch, 0, shift_b=-1)
    assert (shot.images_true_flash, shot.images_shifted) == (6, 3)
    assert shot.flash_shifted is True and shot.flash_shift == "-1:3"
    assert [line.ok for line in _rule4(images)] == [True] * 4
    five = vision8.markdown([shot], images, {"part": "ci"}, data_folder="d").split("## 5.")[1]
    assert "record 1 7i: 3 of 6 images (-1:3)" in five


def test_a_slow_ball_keeps_the_flash_given(tmp_path, monkeypatch) -> None:
    """The made case "slow ball" of the review of #495: steps of 18 px (0.3 radii), one circle
    10 px off. No image gets the true flash of another flash: right numbers and orientations
    give small errors, and a wrong orientation makes rule 4 fail for the two cameras."""
    for wrong, ok in ((0.0, True), (TURN, False)):
        (shot,), images = _analyse(
            tmp_path, monkeypatch, 0, off_px=10.0, wrong_deg=wrong, truth=_slow(18.0)
        )
        assert {i.flash_true for i in images} == {vision8.NO_TRUE_FLASH}
        assert shot.flash_shifted is None
        lines = _rule4(images)
        assert [line.ok for line in lines] == [ok, ok, True, True]
        # No image of the first two lines has a true flash: they do not say "the true flash".
        assert "error against the flash number given 95 %" in lines[0].text
        assert "3 images, 3 without a true flash, 0 with an" in lines[0].text
        assert "error against the true flash 95 %" in lines[2].text


def test_an_image_without_a_true_flash(tmp_path, monkeypatch) -> None:
    """A circle 20 px (0.33 radii) from each true circle: no true flash. The image does not count
    for the shifted shots, and it stays in rule 4 with the error against the flash given."""
    (shot,), images = _analyse(tmp_path, monkeypatch, 0, off_px=20.0)
    (lost,) = [i for i in images if i.flash_true == vision8.NO_TRUE_FLASH]
    assert (lost.camera, lost.flash) == ("a", 4)
    assert lost.centre_px == pytest.approx(math.hypot(0.3, 20.0), abs=1e-3)
    assert lost.error_true_deg is None
    assert lost.checked_error_deg(vision8.AGAINST_TRUE) == lost.error_deg
    assert lost.error_deg == pytest.approx(1.0, abs=1e-6)
    text = _rule4(images)[0].text
    assert "against the true flash" in text
    assert "3 images, 1 without a true flash (their error is against the flash number" in text
    assert (shot.images_true_flash, shot.images_shifted) == (5, 0)
    # With shifted numbers its error is large: rule 4 of camera A fails.
    (shot,), images = _analyse(tmp_path, monkeypatch, -1, off_px=20.0)
    assert shot.flash_shift == "-1:5" and shot.flash_shifted
    assert [line.ok for line in _rule4(images)] == [False, True, True, True]
    # Section 5 gives the number of such images.
    text = vision8.markdown([shot], images, {"part": "ci"}, data_folder="d")
    five = text.split("## 5.")[1].split("## 6.")[0]
    row = next(r for r in five.splitlines() if r.startswith("| `measured` |") and "| A |" in r)
    cells = [c.strip() for c in row.strip("|").split("|")]
    assert cells[4] == "3" and cells[9:11] == ["1", "0"]
    # A shot without an image with a true flash is not known, not "not shifted".
    assert _shot(images_true_flash=0, images_shifted=0).flash_shifted is None
    assert _shot().flash_shifted is None


def test_an_image_without_an_error_is_counted(tmp_path, monkeypatch) -> None:
    """Finding 3 of the review of #495: an image with an orientation, without a true flash and
    with a flash number that the truth does not have. It gets no error, it does not change the
    result of rule 4, and the check and the report tell it."""
    # Flash 4 of camera a gets the number 7: the truth has the flashes 0 to 6.
    _shots, images = _analyse(tmp_path, monkeypatch, 3, off_px=20.0, wrong_deg=150.0)
    (lost,) = [i for i in images if i.flash_true == vision8.NO_TRUE_FLASH]
    assert (lost.flash, lost.oriented, lost.error_deg, lost.error_true_deg) == (7, True, None, None)
    assert lost.without_error(vision8.AGAINST_TRUE)
    # An image without an orientation is not such an image.
    assert not _image(reason="touches", error_deg=None, oriented=False).without_error("true")
    # Good images and this image: the result of the rule stays "pass", and the number is told.
    (shot,), good = _analyse(tmp_path, monkeypatch, 0)
    lines = _rule4([*good, lost])
    assert [line.ok for line in lines] == [True] * 4
    assert "3 images, 0 without a true flash, 1 with an orientation and without an error" in (
        lines[0].text
    )
    assert ", 0 with an orientation and without an error" in lines[1].text
    text = vision8.markdown([shot], [*good, lost], {"part": "ci"}, data_folder="d")
    five = text.split("## 5.")[1].split("## 6.")[0]
    rows = [r for r in five.splitlines() if r.startswith("| `measured` |") and "| 0.5 m |" in r]
    assert [[c.strip() for c in r.strip("|").split("|")][4:11:6] for r in rows[:2]] == [
        ["3", "1"],
        ["2", "0"],
    ]
    # Only such images: there is no error to check, and the line fails and tells the cause.
    (line, *_rest) = _rule4([lost, *[i for i in good if i.camera == "b"]])
    assert not line.ok and "no orientation error, 1 with an orientation" in line.text
    # It goes through the CSV file. Data without the column "oriented": no reason, no error.
    (back,) = vision8.read_images_csv(vision8.images_csv([lost]))
    assert back == lost
    old = _image(flash=9, error_deg=None)
    assert old.oriented is None and old.without_error(vision8.AGAINST_GIVEN)
    shots, images = _part("ci")
    text = vision8.markdown(shots, [*images, old], {"part": "ci"}, data_folder="d")
    assert "3 images, 1 with an orientation and without an error" in text


@pytest.mark.parametrize(
    ("errors", "ok"),
    (
        ([3.99] * 40, True),
        ([4.01] * 40, False),  # the 95 % value: at most 4 degrees
        ([1.0] * 40 + [4.99], True),
        ([1.0] * 40 + [5.01], False),  # the largest value: at most 5 degrees
    ),
)
def test_the_two_limits_of_rule_4(errors: list[float], ok: bool) -> None:
    """The limits by their numbers (vision-design.md section 8.7.1): 95 % within 4 degrees and
    none above 5 degrees, against the true flash and against the flash given."""
    shots, images = _part("ci")
    near = [_image(error_deg=e) for e in errors]
    rest = [i for i in images if (i.distance_m, i.camera) != (0.5, "a")]
    for rows in ((shots, [*near, *rest]), _known(shots, [*near, *rest])):
        lines = [line for line in check(*rows, "ci", complete=True) if line.rule == 4]
        assert [line.ok for line in lines] == [ok, True, True, True]
        assert "(at most 4), largest" in lines[0].text and "(at most 5)" in lines[0].text


def _known(shots: list[Shot], images: list[Image]) -> tuple[list[Shot], list[Image]]:
    """The rows with a true flash that is the flash given."""
    return (
        [replace(s, images_true_flash=8, images_shifted=0) for s in shots],
        [
            replace(i, flash_true=i.flash, centre_px=0.2, error_true_deg=i.error_deg, oriented=True)
            for i in images
        ],
    )


def test_a_mixed_table_uses_the_flash_given_for_all_rows() -> None:
    """Finding 5 of the review of #495: a true flash in only a part of the rows. One comparison
    for all the rows: against the flash given. An error of 33.6 degrees against the flash given
    is then not hidden by its 1.8 degrees against the true flash, and the texts tell it."""
    shots, images = _known(*_part("ci"))
    images.append(
        _image(record=3, flash=2, flash_true=3, error_deg=33.6, error_true_deg=1.8, oriented=True)
    )
    assert vision8.comparison(shots, images) == vision8.AGAINST_TRUE
    assert all(line.ok for line in check(shots, images, "ci", complete=True))
    old = replace(images[0], flash_true=None, centre_px=None, error_true_deg=None, oriented=None)
    meta = {"part": "ci", "jobs": 1, "complete": True}
    # One old image, one old shot, or one old image of another profile.
    for rows in (
        (shots, [old, *images[1:]]),
        ([replace(shots[0], images_true_flash=None), *shots[1:]], images),
        (shots, [*images, replace(old, profile="study")]),
    ):
        assert vision8.comparison(*rows) == vision8.AGAINST_GIVEN_MIXED
        lines = [line for line in check(*rows, "ci", complete=True) if line.rule == 4]
        assert [line.ok for line in lines] == [False, True, True, True]
        assert "against the flash number given 95 %" in lines[0].text
        assert "largest 33.60 deg" in lines[0].text
        assert all("mixed data tables" in line.text for line in lines)
        text = vision8.markdown(*rows, meta, data_folder="d")
        assert vision8.MIXED_DATA_TEXT in text and vision8.OLD_DATA_TEXT not in text
        assert "against its true flash" not in text and "gives the two errors" not in text
        five = text.split("## 5.")[1].split("## 6.")[0]
        assert "Only a part of the rows of the data tables has a true flash" in five
        assert "Not measured: only a part of the rows" in five
        row = next(r for r in five.splitlines() if "| 0.5 m | A |" in r)
        assert [c.strip() for c in row.strip("|").split("|")][7:9] == ["33.60", "0"]


def test_old_shots_without_an_image_get_the_text_for_old_data() -> None:
    """Finding 5 of the review of #495: the shots tell the version of the data also when
    ``images.csv`` has no row."""
    shots, _images = _part("ci")
    assert vision8.comparison(shots, []) == vision8.AGAINST_GIVEN
    text = vision8.markdown(shots, [], {"part": "ci", "complete": True}, data_folder="d")
    assert vision8.OLD_DATA_TEXT in text and "against its true flash" not in text
    new, _images = _known(shots, [])
    assert vision8.comparison(new, []) == vision8.AGAINST_TRUE
    text = vision8.markdown(new, [], {"part": "ci", "complete": True}, data_folder="d")
    assert vision8.OLD_DATA_TEXT not in text and vision8.MIXED_DATA_TEXT not in text


def test_the_report_gives_the_two_errors_and_the_shifted_shots() -> None:
    shots, images = _known(*_part("ci"))
    shots[2] = replace(shots[2], images_shifted=8, flash_shift="-1:8")
    shots[3] = replace(shots[3], images_true_flash=0)
    images += [
        _image(record=3, camera=c, flash=2, flash_true=3, error_deg=33.6, error_true_deg=1.8)
        for c in "ab"
    ]
    meta = {"part": "ci", "jobs": 1, "complete": True}
    text = vision8.markdown(shots, images, meta, data_folder="d")
    assert "**The check of the targets (ci): pass.**" in text
    two = text.split("## 2.")[1].split("## 3.")[0]
    assert "against its true flash" in two and "25 December 2026" in two
    assert "of rule 4 did not change" in two
    assert "0.5 m camera A: orientation error against the true flash 95 %" in two
    assert "no true flash" not in two and "symmetr" not in text
    assert "Section 5 gives the two errors and the shots with shifted flash numbers" in two
    five = text.split("## 5.")[1].split("## 6.")[0]
    row = next(r for r in five.splitlines() if "| 0.5 m | A |" in r)
    cells = [c.strip() for c in row.strip("|").split("|")]
    # Images, median, 95 %, largest (true flash), largest (flash given), no true flash.
    assert cells[4] == "4" and cells[7:11] == ["1.80", "33.60", "0", "0"]
    rows = [r for r in five.split("shifted flash numbers**")[1].splitlines() if "`spin-pl" in r]
    assert [[c.strip() for c in r.strip("|").split("|")][3:] for r in rows] == [
        ["6", "**1**", "1", "record 3 7i: 8 of 8 images (-1:8)"],
        ["6", "**0**", "0", "-"],
    ]
    assert "#494" in five


def test_data_without_a_true_flash_say_it(tmp_path: Path, capsys) -> None:
    """The data tables of a version before the true flash load; rule 4 uses the error against the
    flash given; the report tells it; ``report`` does not change the tables."""
    shots, images = _part("ci")
    images.append(_image(record=3, error_deg=33.6))
    meta = {"part": "ci", "jobs": 1, "time_s": {}, "complete": True}
    data = tmp_path / "data"
    vision8.write_data(data, shots, images, meta)
    new = {
        "shots.csv": ("images_true_flash", "images_shifted", "flash_shift"),
        "images.csv": ("flash_true", "centre_px", "error_true_deg", "oriented"),
    }
    for name, columns in new.items():
        rows = [r.split(",") for r in (data / name).read_text(encoding="utf-8").splitlines()]
        keep = [k for k, c in enumerate(rows[0]) if c not in columns]
        assert len(rows[0]) - len(keep) == len(columns)
        text = "".join(",".join(r[k] for k in keep) + "\n" for r in rows)
        (data / name).write_text(text, encoding="utf-8", newline="\n")
    before = {f.name: f.read_bytes() for f in data.iterdir()}
    back, back_images, _meta = vision8.read_data(data)
    assert back == sorted(shots, key=vision8.sort_key) and len(back_images) == len(images)
    assert vision8.comparison(back, back_images) == vision8.AGAINST_GIVEN
    assert all(s.flash_shifted is None for s in back)
    doc = tmp_path / "report.md"
    assert cli.main(["report", "--data", str(data), "--doc", str(doc)]) == 0
    assert {f.name: f.read_bytes() for f in data.iterdir()} == before
    text = doc.read_text(encoding="utf-8")
    assert vision8.OLD_DATA_TEXT in text
    # Finding 6 of the review of #495: no sentence tells an error that the data do not have.
    assert "against its true flash" not in text and "gives the two errors" not in text
    assert "Section 5 of this report gives only the error against the flash number given" in text
    assert "without an error" not in text and "Without an error" not in text
    assert "FAIL rule 4: 0.5 m camera A: orientation error against the flash number given" in text
    five = text.split("## 5.")[1].split("## 6.")[0]
    assert "against the flash number given" in five
    assert "Not measured: the data tables have no true flash" in five
    capsys.readouterr()
    assert cli.main(["check", "--data", str(data)]) == 1
    out = capsys.readouterr().out
    assert "FAIL rule 4: 0.5 m camera A: orientation error against the flash number given" in out
    # The same images with a true flash: the check passes.
    shots, images = _known(shots, images)
    images[-1] = replace(images[-1], flash_true=4, error_true_deg=1.0)
    vision8.write_data(data, shots, images, meta)
    assert cli.main(["check", "--data", str(data)]) == 0
    assert "against the true flash" in capsys.readouterr().out
    assert vision8.read_data(data)[1] == sorted(
        images, key=lambda i: (i.set, i.distance_m, i.record, i.camera, i.flash)
    )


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
