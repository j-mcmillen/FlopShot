"""The benchmark runner and report (task V2-T5, issue #73; vision-design.md section 12.5).

The small set of CI: two synthetic sessions with small images (320 x 200) at 0.7 m and 0.5 m.

- The empty analysis gives a report with "0 of N shots" for each value (the "Complete when"
  of the issue), no result files by default, and the same bytes for the same inputs.
- A fake "perfect" analysis (it reads the truth: only a test can do that) gives N of N.
- A fake analysis with known errors proves the error calculation, the status counts, the
  one-camera rule and the rule "95 of 100".
"""

from __future__ import annotations

import json
import math
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pytest

import flopshot.analysis
from flopshot.benchmark import cli as bench_cli
from flopshot.benchmark.compare import (
    FAIL,
    NO_SHOTS,
    PASS,
    CentreRow,
    ShotRow,
    centre_check,
    summary_row,
    wrap_deg,
)
from flopshot.benchmark.interface import (
    Analysis,
    Association,
    BallImage,
    BallObservation,
    BallPositions,
    Quality,
    QualityFlag,
    Result,
    ShotValue,
    empty_analysis,
    resolve_analysis,
)
from flopshot.benchmark.report import (
    CENTRE_CHECK_CSV,
    CENTRES_CSV,
    LIMIT_TEXT,
    REPORT_HTML,
    SHOTS_CSV,
    SUMMARY_CSV,
    write_report,
)
from flopshot.benchmark.runner import BenchmarkError, parse_records, run_benchmark
from flopshot.benchmark.targets import SHOT_KEYS, TARGETS
from flopshot.storage import names
from flopshot.storage.fields import FLASH_KEY
from flopshot.storage.lock import LOCK_FILE, SessionLock
from flopshot.storage.results import (
    analysis_file_name,
    analysis_files,
    next_run,
    parse_analysis_file_name,
    read_analysis_file,
    write_analysis_file,
)
from flopshot.synth.cli import full_swing_session
from flopshot.synth.session import write_session
from flopshot.synth.truth import read_truth

FAR_SHOTS = 4
NEAR_SHOTS = 3
UNC = {
    "ball_speed_mps": 0.2,
    "vla_deg": 0.1,
    "hla_deg": 0.1,
    "club_speed_mps": 0.5,
    "spin_rate_rpm": 100.0,
    "spin_axis_deg": 1.0,
}


# ---------------------------------------------------------------- the small set


@pytest.fixture(scope="module")
def made(tmp_path_factory: pytest.TempPathFactory) -> list[Path]:
    root = tmp_path_factory.mktemp("bench-made")
    far = write_session(
        full_swing_session(seed=11, shots=FAR_SHOTS, scale=0.25, distance_m=0.7, name="far"),
        root,
    )
    near = write_session(
        full_swing_session(seed=12, shots=NEAR_SHOTS, scale=0.25, distance_m=0.5, name="near"),
        root,
    )
    return [far.folder, near.folder]


@pytest.fixture
def sessions(made: list[Path], tmp_path: Path) -> list[Path]:
    """Copies of the small set: a test can write into them."""
    out = []
    for folder in made:
        target = tmp_path / "data" / folder.name
        shutil.copytree(folder, target, ignore=shutil.ignore_patterns(LOCK_FILE))
        out.append(target)
    return out


def _files(folder: Path) -> dict[str, bytes]:
    return {p.name: p.read_bytes() for p in sorted(folder.iterdir())}


def _summary(out: Path) -> list[dict[str, str]]:
    import csv

    with (out / SUMMARY_CSV).open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def _all_rows(summary: list[dict[str, str]]) -> dict[str, dict[str, str]]:
    return {r["key"]: r for r in summary if r["group_kind"] == "all"}


def _result_files(folders: list[Path]) -> list[Path]:
    return sorted(p for f in folders for p in (f / names.RECORDS_DIR).rglob("analysis*.json"))


# ---------------------------------------------------------------- fake analyses


def _truth_result(
    truth: dict[str, Any],
    *,
    values: dict[str, ShotValue] | None = None,
    positions: BallPositions | None = None,
    flags: tuple[QualityFlag, ...] = (),
    centre_sigma: float = 0.1,
    centre_offset: float = 0.0,
) -> Result:
    shot = truth["shot"]
    vals = {
        k: (
            ShotValue(k, float(shot[k]), UNC[k], "measured", 1.0, "stereo")
            if shot[k] is not None
            else ShotValue(k)
        )
        for k in SHOT_KEYS
    }
    vals.update(values or {})
    at_rest: dict[str, BallImage | None] = {}
    moving: dict[str, tuple[BallImage, ...]] = {"a": (), "b": ()}
    for cam in ("a", "b"):
        img = truth["ball_at_rest"]["cameras"][cam]
        at_rest[cam] = (
            BallImage(
                BallObservation(
                    cam,
                    0,
                    img["x"] + centre_offset,
                    img["y"],
                    img["r"],
                    centre_sigma,
                    centre_sigma,
                ),
                at_rest=True,
            )
            if img and img["visible"]
            else None
        )
        items = []
        for f in truth["flashes"]:
            img = f["cameras"][cam]
            if f["at_rest"] or not img or not img["visible"]:
                continue
            obs = BallObservation(
                cam, f["frame"], img["x"] + centre_offset, img["y"], img["r"], 0.1, 0.1
            )
            items.append(BallImage(obs, flash=f["flash"], t_us=f["t_us"]))
        moving[cam] = tuple(items)
    word = "ok" if vals["ball_speed_mps"].status == "measured" else "partial"
    return Result(
        quality=Quality(values=vals, result=word, flags=flags, examined=("one_camera",)),
        analysis_version="9.9.9",
        settings_version="1.0.0",
        detector="labels",
        detector_version="1.0.0",
        association=Association(at_rest=at_rest, moving=moving),
        positions=positions or BallPositions("stereo"),
    )


def perfect_analysis(inp: Any, detector: Any = None) -> Result:
    """A fake analysis that returns the truth. Only a test reads the truth in an analysis."""
    return _truth_result(read_truth(inp.record_dir))


def error_analysis(inp: Any, detector: Any = None) -> Result:
    """A fake analysis with known errors, by record number:

    - ball speed: +0.5 % (inside) for records 1 to 3, +2 % (outside) for record 4.
    - VLA: +0.2 degrees, but record 2 is a result from one camera (it does not count).
    - HLA: record 3 has the status estimated (it does not count).
    - club speed: record 1 has no value (status none).
    - spin rate: -5 % (inside).
    - spin axis: +359 degrees, which is -1 degree after the wrap (inside).
    """
    truth = read_truth(inp.record_dir)
    shot = truth["shot"]
    n = int(truth["record"])

    def v(key: str, value: float, status: str = "measured") -> ShotValue:
        return ShotValue(key, value, UNC[key], status, 1.0, "stereo")

    values = {
        "ball_speed_mps": v("ball_speed_mps", shot["ball_speed_mps"] * (1.02 if n == 4 else 1.005)),
        "vla_deg": v("vla_deg", shot["vla_deg"] + 0.2),
        "hla_deg": v("hla_deg", shot["hla_deg"], "estimated" if n == 3 else "measured"),
        "club_speed_mps": ShotValue("club_speed_mps")
        if n == 1
        else v("club_speed_mps", shot["club_speed_mps"]),
        "spin_rate_rpm": v("spin_rate_rpm", shot["spin_rate_rpm"] * 0.95),
        "spin_axis_deg": v("spin_axis_deg", shot["spin_axis_deg"] + 359.0),
    }
    if n == 2:
        return _truth_result(
            truth,
            values=values,
            positions=BallPositions("radius", "a"),
            flags=(QualityFlag("one_camera", ("ball_speed_mps",), "a", "Only camera A."),),
        )
    return _truth_result(truth, values=values)


def failing_analysis(inp: Any, detector: Any = None) -> Result:
    if int(read_truth(inp.record_dir)["record"]) == 2:
        raise RuntimeError("a fault in the test analysis")
    return perfect_analysis(inp)


def _analysis(fn: Any, name: str) -> Analysis:
    return Analysis(name=name, analyse=fn, note=f"The test analysis {name}.")


# ---------------------------------------------------------------- the empty analysis


def test_the_report_runs_with_the_empty_analysis_and_shows_0_of_n(
    sessions: list[Path], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "report"
    assert bench_cli.main([*map(str, sessions), "--out", str(out), "--analysis", "empty"]) == 0
    text = capsys.readouterr().out
    total = FAR_SHOTS + NEAR_SHOTS
    assert "The empty analysis was selected" in text
    assert f"ball_speed_mps: 0 of {total} shots inside the target" in text

    assert sorted(p.name for p in out.iterdir()) == sorted(
        [SHOTS_CSV, SUMMARY_CSV, CENTRES_CSV, CENTRE_CHECK_CSV, REPORT_HTML]
    )
    rows = _all_rows(_summary(out))
    for key in SHOT_KEYS:
        r = rows[key]
        if key == "club_speed_mps":
            # The sessions have no club in the images (no objects.club in truth.json): the
            # club speed has no shots (task V6-T2, the rule of benchmark.compare).
            assert r["shots"] == "0" and r["result"] == "no shots"
            continue
        assert r["inside"] == "0" and r["counted"] == "0" and r["result"] == "fail"
        assert r["none"] == r["shots"] and r["measured"] == "0"
    assert rows["ball_speed_mps"]["shots"] == str(total)
    assert rows["ball_speed_mps"]["required"] == str(math.ceil(0.95 * total))

    page = (out / REPORT_HTML).read_text(encoding="utf-8")
    assert f"0 of {total} shots" in page
    assert LIMIT_TEXT in page
    assert "empty analysis" in page
    for bad in ("<script", "http://", "https://", "<link", "@import", "url("):
        assert bad not in page
    # The groups: the set (the session name), the distance and the club labels.
    for group in ("Result by set: far", "Result by set: near", "0.50 m", "0.70 m", "DR", "7i"):
        assert group in page
    # The empty analysis writes no result file by default.
    assert _result_files(sessions) == []
    assert "The analysis gives no ball centres" in page


def test_the_same_inputs_give_the_same_report_bytes(sessions: list[Path], tmp_path: Path) -> None:
    a, b = tmp_path / "a", tmp_path / "b"
    assert bench_cli.main([*map(str, sessions), "--out", str(a)]) == 0
    assert bench_cli.main([*map(str, sessions), "--out", str(b)]) == 0
    assert _files(a) == _files(b)
    # No absolute path and no computer time in the files.
    for data in _files(a).values():
        assert str(tmp_path).encode() not in data


def test_the_empty_analysis_writes_valid_result_files_on_request(
    sessions: list[Path], tmp_path: Path
) -> None:
    out = tmp_path / "report"
    utc = "2026-12-21T10:00:00Z"
    args = [str(sessions[0]), "--out", str(out), "--write-results", "--utc", utc]
    args += ["--analysis", "empty"]
    assert bench_cli.main(args) == 0
    files = _result_files([sessions[0]])
    assert [p.name for p in files] == [names.ANALYSIS_JSON] * FAR_SHOTS
    data = read_analysis_file(files[0])
    assert data["origin"] == "benchmark" and data["run"] == 1 and data["record"] == 1
    assert data["result"] == "failed" and data["error"]
    assert data["created_utc"] == "2026-12-21T10:00:00.000000Z"
    assert set(data["shot"]) == set(SHOT_KEYS)
    for key in SHOT_KEYS:
        assert data["shot"][key] == {
            "value": None,
            "uncertainty": None,
            "status": "none",
            "confidence": None,
            "method": None,
        }
    # A second run adds analysis_2.json and changes no file.
    before = files[0].read_bytes()
    assert bench_cli.main([str(sessions[0]), "--out", str(out), "--no-write-results"]) == 0
    assert bench_cli.main(args) == 0
    record = sessions[0] / names.RECORDS_DIR / "0001_shot"
    assert [r for r, _ in analysis_files(record)] == [1, 2]
    assert files[0].read_bytes() == before
    assert read_analysis_file(record / "analysis_2.json")["run"] == 2
    assert "Report time: 2026-12-21T10:00:00.000000Z" in (out / REPORT_HTML).read_text("utf-8")


# ---------------------------------------------------------------- fake analyses


def test_a_perfect_analysis_gives_n_of_n(sessions: list[Path], tmp_path: Path) -> None:
    run = run_benchmark(sessions, _analysis(perfect_analysis, "perfect"), write_results=False)
    out = tmp_path / "report"
    write_report(run, out)
    rows = _all_rows(_summary(out))
    total = FAR_SHOTS + NEAR_SHOTS
    for key in SHOT_KEYS:
        r = rows[key]
        if key == "club_speed_mps":
            # No club in the images: not in M (task V6-T2).
            assert r["shots"] == "0" and r["result"] == "no shots"
            continue
        assert r["shots"] == str(total), key
        assert r["inside"] == r["shots"] == r["counted"] == r["measured"]
        assert r["result"] == PASS
        assert float(r["error_max_abs"]) == 0.0
    # The centres agree with the truth circles; the image of the ball centre is apart.
    assert run.centres and run.unmatched_centres == 0
    assert all(c.dx == 0.0 and c.dy == 0.0 and c.dr == 0.0 for c in run.centres)
    assert any(c.dcx is not None and abs(c.dcx) > 0.0 for c in run.centres)
    page = (out / REPORT_HTML).read_text(encoding="utf-8")
    assert f"{total} of {total} shots" in page
    assert "9.9.9" in page  # the analysis version


def test_known_errors_status_counts_and_the_one_camera_rule(
    sessions: list[Path], tmp_path: Path
) -> None:
    # The club speed counts only for a shot with a club in the images (objects.club in
    # truth.json, task V6-T2). The copies of this test get a minimal club object.
    for truth_file in (sessions[0] / names.RECORDS_DIR).rglob("truth.json"):
        data = json.loads(truth_file.read_text(encoding="utf-8"))
        data["objects"] = {"club": {"club_speed_mps": data["shot"]["club_speed_mps"]}}
        truth_file.write_text(json.dumps(data), encoding="utf-8")
    run = run_benchmark([sessions[0]], _analysis(error_analysis, "errors"), write_results=False)
    by = {(r.record, r.key): r for r in run.rows}
    out = tmp_path / "report"
    write_report(run, out)
    rows = _all_rows(_summary(out))

    # Ball speed: 0.5 % and 2 %; record 2 is from one camera. 2 of 4 inside; 95 of 100 needs
    # 4 of 4.
    assert by[(1, "ball_speed_mps")].error_pct == pytest.approx(0.5)
    assert by[(4, "ball_speed_mps")].error_pct == pytest.approx(2.0)
    assert by[(4, "ball_speed_mps")].inside is False
    r = rows["ball_speed_mps"]
    assert (r["shots"], r["inside"], r["required"], r["result"]) == ("4", "2", "4", FAIL)
    # Record 2 is from one camera: measured, inside the limit, but it does not count.
    assert by[(2, "ball_speed_mps")].counts is False
    assert by[(2, "ball_speed_mps")].inside is False
    # VLA: +0.2 degrees for all; record 2 does not count.
    assert by[(1, "vla_deg")].error == pytest.approx(0.2)
    assert by[(1, "vla_deg")].z == pytest.approx(2.0)
    r = rows["vla_deg"]
    assert (r["inside"], r["one_camera"], r["counted"], r["result"]) == ("3", "1", "3", FAIL)
    # HLA: record 3 estimated: shown, not counted.
    r = rows["hla_deg"]
    assert (r["measured"], r["estimated"], r["inside"], r["estimated_count"]) == (
        "3",
        "1",
        "2",
        "1",
    )
    # Club speed: record 1 has no value.
    r = rows["club_speed_mps"]
    assert (r["none"], r["measured"], r["inside"]) == ("1", "3", "2")
    assert by[(1, "club_speed_mps")].error is None
    # Spin rate -5 %: inside 10 %.
    assert by[(3, "spin_rate_rpm")].target_error == pytest.approx(-5.0)
    # Spin axis +359 degrees: -1 degree after the wrap, inside 3 degrees.
    assert by[(1, "spin_axis_deg")].error == pytest.approx(-1.0)
    assert rows["spin_axis_deg"]["inside"] == "3"  # record 2 does not count


def test_an_exception_in_the_analysis_is_a_failed_result(
    sessions: list[Path], tmp_path: Path
) -> None:
    run = run_benchmark([sessions[0]], _analysis(failing_analysis, "failing"), write_results=True)
    bad = [o for o in run.outcomes if o.error]
    assert [o.record for o in bad] == [2]
    assert "a fault in the test analysis" in (bad[0].error or "")
    data = read_analysis_file(sessions[0] / names.RECORDS_DIR / "0002_shot" / names.ANALYSIS_JSON)
    assert data["result"] == "failed" and "RuntimeError" in data["error"]
    ok = read_analysis_file(sessions[0] / names.RECORDS_DIR / "0001_shot" / names.ANALYSIS_JSON)
    assert ok["result"] == "ok" and ok["origin"] == "benchmark"
    assert ok["cameras_used"] == ["a", "b"]
    truth = read_truth(sessions[0] / names.RECORDS_DIR / "0001_shot")
    assert ok["shot"]["ball_speed_mps"]["value"] == pytest.approx(truth["shot"]["ball_speed_mps"])
    assert ok["shot"]["ball_speed_mps"]["status"] == "measured"
    out = tmp_path / "report"
    write_report(run, out)
    rows = _all_rows(_summary(out))
    assert rows["ball_speed_mps"]["failed"] == "1"
    assert rows["ball_speed_mps"]["inside"] == "3"


def test_the_rule_95_of_100() -> None:
    t = TARGETS["ball_speed_mps"]
    assert (t.required(100), t.required(20), t.required(4), t.required(1)) == (95, 19, 4, 1)

    def rows(inside: int, total: int) -> list[ShotRow]:
        return [
            ShotRow(
                "s",
                "x",
                i + 1,
                "DR",
                "0.60 m",
                "vla_deg",
                10.0,
                10.0 + (0.1 if i < inside else 1.0),
                0.1,
                "measured",
                "stereo",
                1.0,
                "a+b",
                "",
                True,
                0.0,
                0.0,
                0.1 if i < inside else 1.0,
                i < inside,
                1.0,
                "",
            )  # fmt: skip
            for i in range(total)
        ]

    assert summary_row("all", "all", "vla_deg", rows(95, 100)).verdict == PASS
    assert summary_row("all", "all", "vla_deg", rows(94, 100)).verdict == FAIL
    assert summary_row("all", "all", "vla_deg", []).verdict == NO_SHOTS
    assert summary_row("all", "all", "vla_deg", rows(94, 100)).text() == "94 of 100 shots"


def test_wrap_deg() -> None:
    assert wrap_deg(359.0) == pytest.approx(-1.0)
    assert wrap_deg(-359.0) == pytest.approx(1.0)
    assert wrap_deg(180.0) == 180.0 and wrap_deg(-180.0) == 180.0
    assert wrap_deg(0.25) == 0.25 and wrap_deg(720.5) == pytest.approx(0.5)


def _centre_rows(errors: np.ndarray, sigma: float) -> list[CentreRow]:
    return [
        CentreRow(
            "s",
            "x",
            1,
            "a",
            0,
            1,
            False,
            100.0,
            100.0,
            20.0,
            None,
            None,
            100.0 + e[0],
            100.0 + e[1],
            20.0 + e[2],
            sigma,
            sigma,
            float(e[0]),
            float(e[1]),
            float(e[2]),
            None,
            None,
            sigma,
        )  # fmt: skip
        for e in errors
    ]


def test_the_check_of_the_reported_centre_uncertainty() -> None:
    rng = np.random.default_rng(5)
    errors = rng.normal(0.0, 0.3, size=(4000, 3))
    good = centre_check("s", _centre_rows(errors, 0.3))
    assert good.verdict == PASS and good.suggested_floor_px is None
    assert good.zx.sd == pytest.approx(1.0, abs=0.05)
    # The reported uncertainty is too small by a factor of 2: the report gives a new floor.
    bad = centre_check("s", _centre_rows(errors, 0.15))
    assert bad.verdict == FAIL
    assert bad.suggested_floor_px == pytest.approx(0.3, abs=0.01)
    assert "0.30" in bad.text()
    # A bias of the centre fails the mean.
    biased = centre_check("s", _centre_rows(errors + [0.15, 0.0, 0.0], 0.3))
    assert biased.verdict == FAIL and biased.zx.mean == pytest.approx(0.5, abs=0.05)
    assert centre_check("s", _centre_rows(errors[:1], 0.3)).verdict == NO_SHOTS


def test_the_centre_check_runs_on_the_set(sessions: list[Path], tmp_path: Path) -> None:
    def offset(inp: Any, detector: Any = None) -> Result:
        return _truth_result(read_truth(inp.record_dir), centre_offset=0.5)

    run = run_benchmark([sessions[0]], _analysis(offset, "offset"), write_results=False)
    out = tmp_path / "report"
    write_report(run, out)
    text = (out / CENTRE_CHECK_CSV).read_text(encoding="utf-8").splitlines()
    assert text[0].startswith("set,centres,zx_mean")
    assert text[1].startswith("all,") and text[2].startswith("far,")
    assert ",fail," in text[1]
    assert all(c.dx == pytest.approx(0.5) for c in run.centres)
    assert "Set centre_sigma_floor_px to" in (out / REPORT_HTML).read_text("utf-8")


def test_ball_images_in_the_contact_phase_are_reported_apart(tmp_path: Path) -> None:
    """A shot with the club model: the second flash is in the contact phase (the ball on the
    club face). ``centres.csv`` marks its centres ``in_contact`` and the report gives the
    count (shot record format section 13.2, issue #166)."""
    import csv

    from flopshot.synth import ShotSpec, pattern_around_launch
    from flopshot.synth.objects import ClubOptions, SceneOptions, club_shot, record_spec
    from flopshot.synth.session import SessionSpec
    from flopshot.synth.sets.profiles import PROFILES, unit

    rig, g = unit(PROFILES["study"], 0.6, 0.25)
    shot = ShotSpec(
        ball_speed_mps=66.6,
        vla_deg=10.9,
        hla_deg=0.0,
        launch_us=20_000_000.0,
        club_speed_mps=45.0,
    )
    options = SceneOptions(club=ClubOptions())
    shot = club_shot(shot, options.club, "DR")
    first_after = 0.5 * shot.contact_time_us
    pat = pattern_around_launch(shot.impact_us, before=1, after=2, first_after_us=first_after)
    rec = record_spec(shot, pat, options, rig=rig, geometry=g, club="DR", noise=False)
    written = write_session(SessionSpec(rig, g, [rec], seed=4, name="contact"), tmp_path / "d")
    truth = read_truth(written.records[0].path)
    assert [f["in_contact"] for f in truth["flashes"]] == [False, True, False]
    assert [f["at_rest"] for f in truth["flashes"]] == [True, False, False]

    def exact(inp: Any, detector: Any = None) -> Result:
        return _truth_result(read_truth(inp.record_dir))

    run = run_benchmark([written.folder], _analysis(exact, "exact"), write_results=False)
    assert run.contact_images == 2  # one flash, two cameras
    out = tmp_path / "report"
    write_report(run, out)
    with (out / CENTRES_CSV).open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    contact = [r for r in rows if r["in_contact"] == "yes"]
    assert {(r["camera"], r[FLASH_KEY]) for r in contact} == {("a", "1"), ("b", "1")}
    assert all(r["in_contact"] == "no" for r in rows if r not in contact)
    page = (out / REPORT_HTML).read_text(encoding="utf-8")
    assert "The truth has 2 ball images in the contact phase" in page
    assert "2 of the ball centres are of these images" in page


# ---------------------------------------------------------------- sessions and options


def test_a_session_that_is_not_synthetic_is_refused_unless_copied(
    sessions: list[Path], tmp_path: Path
) -> None:
    folder = sessions[0]
    info = json.loads((folder / names.SESSION_JSON).read_text(encoding="utf-8"))
    del info["synthetic"]
    (folder / names.SESSION_JSON).write_text(json.dumps(info, indent=1), encoding="utf-8")
    analysis = _analysis(perfect_analysis, "perfect")
    with pytest.raises(BenchmarkError, match="not a synthetic session"):
        run_benchmark([folder], analysis)

    def content() -> list[Path]:  # the lock file can stay (shot record format, section 6.1)
        return sorted(p.relative_to(folder) for p in folder.rglob("*") if p.name != LOCK_FILE)

    before = content()
    copies = tmp_path / "copies"
    run = run_benchmark([folder], analysis, copy_to=copies)
    assert run.sessions[0].copied and run.written == FAR_SHOTS
    assert content() == before
    assert len(_result_files([copies / folder.name])) == FAR_SHOTS
    with pytest.raises(BenchmarkError, match="exists"):
        run_benchmark([folder], analysis, copy_to=copies)
    assert bench_cli.main([str(folder), "--out", str(tmp_path / "r")]) == 1


def test_the_session_lock_is_taken_to_write(sessions: list[Path]) -> None:
    lock = SessionLock.acquire(sessions[0])
    try:
        with pytest.raises(BenchmarkError, match="in use"):
            run_benchmark([sessions[0]], _analysis(perfect_analysis, "perfect"))
        # Without a write, the lock is not necessary.
        run = run_benchmark([sessions[0]], _analysis(perfect_analysis, "p"), write_results=False)
        assert len(run.outcomes) == FAR_SHOTS
    finally:
        lock.release()
    assert _result_files([sessions[0]]) == []


def test_partial_folders_are_ignored_and_records_can_be_selected(sessions: list[Path]) -> None:
    folder = sessions[0]
    src = folder / names.RECORDS_DIR / "0001_shot"
    shutil.copytree(src, folder / names.RECORDS_DIR / "0009_shot.partial")
    run = run_benchmark([folder], resolve_analysis("empty"))
    assert [o.record for o in run.outcomes] == [1, 2, 3, 4]
    assert run.sessions[0].partial == 1
    run = run_benchmark([folder], resolve_analysis("empty"), records=parse_records("2-3"))
    assert [o.record for o in run.outcomes] == [2, 3]
    assert parse_records("1,4,7-9") == {1, 4, 7, 8, 9}
    for bad in ("", "3-1", "a", "0"):
        with pytest.raises(ValueError):
            parse_records(bad)


def test_a_record_without_truth_is_not_used(sessions: list[Path]) -> None:
    (sessions[0] / names.RECORDS_DIR / "0003_shot" / names.TRUTH_JSON).unlink()
    run = run_benchmark([sessions[0]], resolve_analysis("empty"))
    assert [o.record for o in run.outcomes] == [1, 2, 4]
    assert run.sessions[0].skipped == ["record 3: no truth.json"]


def test_the_set_name_comes_from_the_synthetic_mark(sessions: list[Path]) -> None:
    folder = sessions[1]
    info = json.loads((folder / names.SESSION_JSON).read_text(encoding="utf-8"))
    info["synthetic"]["set"] = "full-swing-0.5m"
    (folder / names.SESSION_JSON).write_text(json.dumps(info, indent=1), encoding="utf-8")
    run = run_benchmark(sessions, resolve_analysis("empty"))
    assert run.set_names == ["far", "full-swing-0.5m"]


# ---------------------------------------------------------------- the analysis lookup


def test_the_analysis_is_found_at_run_time(monkeypatch: pytest.MonkeyPatch) -> None:
    # Vision 4 (task V4-T4) gives analyse_record and record_input: "auto" finds them, and the
    # input has the calibration of the synthetic session.
    real = resolve_analysis("auto")
    assert not real.empty and real.analyse is flopshot.analysis.analyse_record
    assert "SyntheticCalibrationProvider" in real.note
    monkeypatch.delattr(flopshot.analysis, "analyse_record")
    a = resolve_analysis("auto")
    assert a.empty and a.analyse is empty_analysis and "does not exist" in a.note
    monkeypatch.setattr(flopshot.analysis, "analyse_record", perfect_analysis, raising=False)
    monkeypatch.delattr(flopshot.analysis, "record_input")
    b = resolve_analysis("auto")
    assert not b.empty and b.analyse is perfect_analysis
    assert "record_input does not exist" in b.note
    c = resolve_analysis("test_benchmark:perfect_analysis")
    assert c.analyse.__name__ == "perfect_analysis"
    for bad in ("nothing", "no_such_module_x:f", "test_benchmark:no_such_function"):
        with pytest.raises(ValueError):
            resolve_analysis(bad)


def test_the_command_takes_an_analysis_by_name(
    sessions: list[Path], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "report"
    args = [str(sessions[1]), "--out", str(out), "--analysis", "test_benchmark:perfect_analysis"]
    assert bench_cli.main(args) == 0
    assert f"ball_speed_mps: {NEAR_SHOTS} of {NEAR_SHOTS} shots" in capsys.readouterr().out
    # A real analysis writes result files by default.
    assert len(_result_files([sessions[1]])) == NEAR_SHOTS
    assert bench_cli.main([str(sessions[1]), "--analysis", "bad name"]) == 2


# ---------------------------------------------------------------- the result file rule


def test_the_names_of_the_result_files() -> None:
    assert analysis_file_name(1) == "analysis.json"
    assert analysis_file_name(2) == "analysis_2.json"
    assert parse_analysis_file_name("analysis.json") == 1
    assert parse_analysis_file_name("analysis_12.json") == 12
    for bad in ("analysis_1.json", "analysis_02.json", "analysis_2.json.ab.tmp", "x.json"):
        assert parse_analysis_file_name(bad) is None
    with pytest.raises(ValueError):
        analysis_file_name(0)


def test_the_result_writer_takes_the_next_free_name(sessions: list[Path]) -> None:
    record = sessions[0] / names.RECORDS_DIR / "0001_shot"
    assert next_run(record) == 1

    def build(run: int) -> dict[str, Any]:
        return {"format": "flopshot-analysis", "format_version": 1, "run": run}

    assert write_analysis_file(record, build) == (1, record / "analysis.json")
    (record / "analysis_2.json").write_text("{}", encoding="utf-8")  # an other writer
    assert write_analysis_file(record, build)[0] == 3
    assert not list(record.glob("*.tmp"))
    partial = sessions[0] / names.RECORDS_DIR / "0007_shot.partial"
    partial.mkdir()
    with pytest.raises(ValueError, match="partial"):
        write_analysis_file(partial, build)
    with pytest.raises(ValueError, match="run"):
        write_analysis_file(record, lambda run: {"run": run + 1})


def test_benchmark_does_not_import_qt() -> None:
    code = (
        "import sys, flopshot.benchmark, flopshot.benchmark.cli, flopshot.storage.results; "
        "qt = ('PySide6', 'pyqtgraph', 'shiboken6'); "
        "sys.exit(1 if [m for m in sys.modules if m.split('.')[0] in qt] else 0)"
    )
    assert subprocess.run([sys.executable, "-c", code], check=False).returncode == 0
