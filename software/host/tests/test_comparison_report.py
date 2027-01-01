"""Tests of the comparison report ``flopshot-compare`` (task V6-T4, issue #97;
vision-design.md section 12.7).

- A small synthetic session (set two-images, profile study, 0.6 m, size ci, 2 shots),
  analysed with ``flopshot-analyse`` (``flopshot.analysis.cli.main``), and a copy of it with
  another folder name: two sessions.
- A copy of a session with a hand-set ``analysis_2.json`` in each record: club speed, radar
  values, comparison values and impact times that ``check_analysis_object`` accepts. The test
  calculates the expected numbers by hand.
- The columns and their sequence, the column rules, the summary statistics, the exit codes, a
  record without a result, a result of a later format, two sessions in one call, repeatable
  files with ``--utc``, the HTML without a script.
- A session recorded with the simulated controller (``flopshot-record --sim``), analysed by
  ``flopshot-analyse``, then compared.

The report never writes into a session folder: each test compares the files of the sessions
before and after.
"""

from __future__ import annotations

import ast
import copy
import csv
import hashlib
import html
import io
import json
import math
import shutil
import time
from pathlib import Path
from typing import Any

import pytest
from integration_rig import session_folder

from flopshot.analysis.cli import main as analyse
from flopshot.core.checks import SPEED_OF_SOUND_M_S
from flopshot.core.config import MIC_DISTANCE_M
from flopshot.dataset import comparison
from flopshot.dataset.comparison import (
    EXIT_BAD_ARGUMENT,
    EXIT_NO_RESULT,
    EXIT_OK,
    EXIT_SESSION,
    REPORT_HTML,
    SHOTS_CSV,
    SUMMARY_CSV,
    main,
)
from flopshot.dataset.mic_distance import MicDistance, MicDistances
from flopshot.storage.reader import read_session, read_shot
from flopshot.storage.results import check_analysis_object, read_analysis_file, write_analysis_file
from flopshot.synth.sets.build import jobs, write_job

UTC = "2026-12-12T10:00:00Z"

#: The columns of comparison_shots.csv, in the sequence of the contract (section 3.4).
SHOT_COLUMNS = [
    "session", "record", "analysis_file", "analysis_version", "result",
    "club_speed_mps", "club_speed_sigma_mps", "club_speed_status", "club_speed_method",
    "radar_club_speed_mps", "radar_club_speed_status", "radar_club_difference",
    "ball_speed_mps", "ball_speed_status", "radar_ball_speed_mps", "radar_ball_speed_status",
    "radar_ball_difference",
    "launch_us", "impact_us", "mic_us", "mic_distance_m", "mic_distance_source",
    "sound_delay_us", "mic_impact_us", "mic_difference_us", "radar_us", "radar_lead_us",
    "first_flash_us", "note",
]  # fmt: skip
SUMMARY_COLUMNS = [
    "session", "shots", "with_result", "quantity", "n", "n_estimated", "mean", "sd", "median",
    "p95_abs", "min", "max",
]  # fmt: skip
QUANTITIES = [
    "radar_club_difference",
    "radar_ball_difference",
    "mic_difference_us",
    "radar_lead_us",
]


# ---------------------------------------------------------------- the sessions


@pytest.fixture(scope="module")
def sessions(tmp_path_factory: pytest.TempPathFactory) -> list[Path]:
    """Two analysed sessions: a ci session of the set two-images, analysed by flopshot-analyse,
    and a copy of it with another folder name (a second render takes about 18 s)."""
    root = tmp_path_factory.mktemp("compare-made")
    (job,) = jobs(sets=["two-images"], profiles=["study"], distances=[0.6], size="ci", count=2)
    folder = write_job(job, root).folder
    assert analyse([str(folder), "--utc", UTC]) == 0
    other = Path(shutil.copytree(folder, root / f"{folder.name}-b"))
    return [folder, other]


def _copy(session: Path, where: Path) -> Path:
    where.mkdir(parents=True, exist_ok=True)
    return Path(shutil.copytree(session, where / session.name))


def _records(session: Path) -> list[Path]:
    return [ref.path for ref in read_session(session).records]


def _hand_set(record_dir: Path, club: float, radar_club: float, **times: float | None) -> dict:
    """``analysis_2.json``: a copy of ``analysis.json`` with a measured club speed, a radar club
    speed, a radar ball speed and the given times. The shot ball speed stays "none", thus the
    ball difference is null (section 12.7)."""
    data = read_analysis_file(record_dir / "analysis.json")
    obj = copy.deepcopy(data)
    obj["shot"]["club_speed_mps"] = {
        "value": 0.7 * club + 0.3 * radar_club,
        "uncertainty": 0.33,
        "status": "measured",
        "confidence": 0.8,
        "method": "fusion",
    }
    # The report compares the two sources, not the fusion.
    obj["club_speed_sources"] = {
        "rule": "merged",
        "images": {"value": club, "uncertainty": 0.6, "weight": 0.7, "method": "stereo"},
        "radar": {"value": radar_club, "uncertainty": 0.4, "weight": 0.3, "method": "radar"},
        "difference": (club - radar_club) / radar_club,
        "z": 0.0,
    }
    obj["radar"]["club_speed_mps"] = {
        "value": radar_club,
        "uncertainty": 0.4,
        "status": "measured",
        "confidence": None,
        "method": "radar",
    }
    obj["radar"]["ball_speed_mps"] = {
        "value": 60.0,
        "uncertainty": 0.5,
        "status": "measured",
        "confidence": None,
        "method": "radar",
    }
    obj["comparison"] = {
        "radar_club_difference": (club - radar_club) / radar_club,
        "radar_ball_difference": None,
    }
    obj["times"].update(times)
    obj["result"] = "partial"
    obj["error"] = None

    def build(run: int) -> dict:
        return {**obj, "run": run}

    run, _ = write_analysis_file(record_dir, build, check=True)
    assert run == 2
    assert check_analysis_object(build(2)) == []
    return build(2)


def _controller(record_dir: Path) -> dict[str, Any]:
    rec = read_shot(record_dir).controller_record
    assert isinstance(rec, dict)
    return rec


@pytest.fixture(scope="module")
def hand_set(sessions: list[Path], tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    """A copy of the first session with ``analysis_2.json`` in its two records:
    record 1: club 40 m/s, radar 39 m/s, impact = mic_us - 2900 us, mic_difference_us null;
    record 2: club 30 m/s, radar 32 m/s, impact = radar_us + 5000 us, mic_difference_us 123."""
    folder = _copy(sessions[0], tmp_path_factory.mktemp("compare-hand"))
    r1, r2 = _records(folder)
    c1, c2 = _controller(r1), _controller(r2)
    impact1 = float(c1["mic_us"]) - 2900.0
    impact2 = float(c2["radar_us"]) + 5000.0
    _hand_set(r1, 40.0, 39.0, impact_us=impact1, mic_difference_us=None)
    _hand_set(r2, 30.0, 32.0, impact_us=impact2, mic_difference_us=123.0)
    return {"folder": folder, "c1": c1, "c2": c2, "impact1": impact1, "impact2": impact2}


# ---------------------------------------------------------------- helpers


def _snapshot(folder: Path) -> dict[str, str]:
    """The relative path and the SHA-256 of each file of a folder."""
    return {
        p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(folder.rglob("*"))
        if p.is_file()
    }


def _run(args: list[str], *folders: Path) -> int:
    """``main(args)``; asserts that no file of the session folders changed."""
    before = [_snapshot(f) for f in folders]
    code = main(args)
    assert [_snapshot(f) for f in folders] == before, "the report changed a session folder"
    return code


def _read_csv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    data = path.read_bytes()
    assert data.startswith(b"\xef\xbb\xbf"), "a CSV file has a byte order mark"
    text = data.decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(text))
    return list(reader.fieldnames or []), list(reader)


def _num(text: str) -> float | None:
    return None if text == "" else float(text)


def _close(text: str, expected: float) -> bool:
    """A cell of 6 significant digits against the exact value."""
    return math.isclose(float(text), expected, rel_tol=1e-5, abs_tol=1e-9)


def _first_flash(record_dir: Path) -> int:
    record = read_shot(record_dir)
    return min(t for cam in record.cameras.values() for fr in cam.frames for t in fr.flash_us)


# ---------------------------------------------------------------- the columns and the rules


def test_the_columns_are_the_columns_of_the_contract_in_their_sequence(
    sessions: list[Path], tmp_path: Path
) -> None:
    out = tmp_path / "out"
    assert _run([str(sessions[0]), "--out", str(out), "--utc", UTC], sessions[0]) == EXIT_OK
    head, rows = _read_csv(out / SHOTS_CSV)
    assert head == SHOT_COLUMNS
    assert list(comparison.SHOT_COLUMNS) == SHOT_COLUMNS
    head, summary = _read_csv(out / SUMMARY_CSV)
    assert head == SUMMARY_COLUMNS
    assert [r["quantity"] for r in summary] == QUANTITIES * 2
    assert [r["session"] for r in summary] == [sessions[0].name] * 4 + ["all"] * 4
    assert len(rows) == 2


def test_a_session_without_radar_values_gives_empty_cells_and_the_notes(
    sessions: list[Path], tmp_path: Path
) -> None:
    """Today's synthetic sessions: no radar value (the toy radar of the simulator, decision
    D6), and the ci images give no club speed. Each value that is not known is an empty
    cell; the note tells why."""
    out = tmp_path / "out"
    assert _run([str(sessions[0]), "--out", str(out), "--utc", UTC], sessions[0]) == EXIT_OK
    _, rows = _read_csv(out / SHOTS_CSV)
    for row, record_dir in zip(rows, _records(sessions[0]), strict=True):
        data = read_analysis_file(record_dir / "analysis.json")
        rec = _controller(record_dir)
        assert row["session"] == sessions[0].name
        assert row["analysis_file"] == "analysis.json"
        assert row["analysis_version"] == data["analysis_version"]
        assert row["result"] == data["result"]
        assert row["radar_club_speed_status"] == "none"
        assert row["radar_ball_speed_status"] == "none"
        for key in ("radar_club_speed_mps", "radar_club_difference", "radar_ball_difference"):
            assert row[key] == ""
        assert row["club_speed_status"] == data["shot"]["club_speed_mps"]["status"]
        # The times of shot.json are there, also without an analysis value.
        assert row["mic_us"] == str(rec["mic_us"])
        assert row["radar_us"] == str(rec["radar_us"])
        assert (row["mic_distance_m"], row["mic_distance_source"]) == ("1", "default")
        assert _close(row["sound_delay_us"], 1e6 / 343.0)
        assert _close(row["mic_impact_us"], rec["mic_us"] - 1e6 / 343.0)
        assert row["first_flash_us"] == str(_first_flash(record_dir))
        assert "radar none" in row["note"].split("; ")
        if row["club_speed_status"] == "none":
            assert "club speed none" in row["note"]
    html_text = (out / REPORT_HTML).read_text(encoding="utf-8")
    assert "No shot record has a radar value" in html_text
    assert "no value" in html_text
    assert "<script" not in html_text.lower()


def test_the_hand_set_values_and_the_column_rules(hand_set: dict, tmp_path: Path) -> None:
    folder = hand_set["folder"]
    out = tmp_path / "out"
    assert _run([str(folder), "--out", str(out), "--utc", UTC], folder) == EXIT_OK
    _, (row1, row2) = _read_csv(out / SHOTS_CSV)
    c1 = hand_set["c1"]
    delay = 1e6 / 343.0

    # The best result: analysis_2.json (the same analysis_version, the higher run).
    assert row1["analysis_file"] == row2["analysis_file"] == "analysis_2.json"
    assert row1["result"] == "partial"
    assert (row1["club_speed_mps"], row1["club_speed_sigma_mps"]) == ("40", "0.6")
    assert (row1["club_speed_status"], row1["club_speed_method"]) == ("measured", "stereo")
    assert (row1["radar_club_speed_mps"], row1["radar_club_speed_status"]) == ("39", "measured")
    assert _close(row1["radar_club_difference"], 1.0 / 39.0)
    assert (row1["radar_ball_speed_mps"], row1["radar_ball_speed_status"]) == ("60", "measured")
    # The shot ball speed has the status none: the difference is null (section 12.7).
    assert row1["ball_speed_status"] == "none" and row1["radar_ball_difference"] == ""
    assert _close(row2["radar_club_difference"], -2.0 / 32.0)

    # mic_impact_us = mic_us - sound delay; mic_difference_us from shot.json when the
    # analysis value is null (record 1), else the analysis value (record 2).
    assert _num(row1["impact_us"]) == pytest.approx(hand_set["impact1"], abs=0.05)
    assert _close(row1["mic_impact_us"], c1["mic_us"] - delay)
    assert _close(row1["mic_difference_us"], delay - 2900.0)  # 15.4519 us
    assert row2["mic_difference_us"] == "123"
    # radar_lead_us = impact_us - radar_us.
    assert _close(row1["radar_lead_us"], hand_set["impact1"] - c1["radar_us"])
    assert row2["radar_lead_us"] == "5000"
    assert row1["note"] == ""
    # The value of the analysis is used for record 2: the note tells it (finding D4).
    assert row2["note"] == comparison.NOTE_MIC_FROM_ANALYSIS
    r1, r2 = _records(folder)
    assert row1["first_flash_us"] == str(_first_flash(r1))
    assert row2["first_flash_us"] == str(_first_flash(r2))


def test_the_summary_statistics_are_the_numbers_calculated_by_hand(
    hand_set: dict, tmp_path: Path
) -> None:
    folder = hand_set["folder"]
    out = tmp_path / "out"
    assert _run([str(folder), "--out", str(out), "--utc", UTC], folder) == EXIT_OK
    _, summary = _read_csv(out / SUMMARY_CSV)
    mine = {r["quantity"]: r for r in summary if r["session"] == folder.name}
    every = {r["quantity"]: r for r in summary if r["session"] == "all"}
    lead1 = hand_set["impact1"] - hand_set["c1"]["radar_us"]
    by_hand = {
        "radar_club_difference": (1.0 / 39.0, -2.0 / 32.0),
        "mic_difference_us": (1e6 / 343.0 - 2900.0, 123.0),
        "radar_lead_us": (lead1, 5000.0),
    }
    for q, (a, b) in by_hand.items():
        for row in (mine[q], every[q]):
            assert (row["shots"], row["with_result"], row["n"]) == ("2", "2", "2")
            assert row["n_estimated"] == "0"
            lo, hi = sorted((abs(a), abs(b)))
            assert _close(row["mean"], (a + b) / 2)
            assert _close(row["sd"], abs(a - b) / math.sqrt(2))  # sample SD of 2 values
            assert _close(row["median"], (a + b) / 2)
            assert _close(row["p95_abs"], lo + 0.95 * (hi - lo))  # linear percentile
            assert _close(row["min"], min(a, b)) and _close(row["max"], max(a, b))
    row = mine["radar_ball_difference"]
    assert row["n"] == "0"
    assert [row[k] for k in ("mean", "sd", "median", "p95_abs", "min", "max")] == [""] * 6


def test_equal_values_give_an_exact_standard_deviation_of_0() -> None:
    """Finding D7e: no rounding residue (before: 3.47031e-18)."""
    v = 0.1 + 0.2
    row = comparison.summary_row("s", 3, 3, "radar_club_difference", [v, v, v])
    assert (row.n, row.mean, row.sd, row.median, row.min, row.max) == (3, v, 0.0, v, v, v)
    assert comparison.fmt(row.sd) == "0"


def test_the_summary_of_a_speed_difference_uses_only_measured_image_values() -> None:
    """Finding D5: an "estimated" image value (for example ``ball_depth``, about 4 %) is not in
    the statistics; ``n_estimated`` counts it. The time quantities have no image status."""
    rows = [
        comparison.ShotRow("s", 1, "analysis.json", club_speed_status="measured",
                           radar_club_difference=0.01, mic_difference_us=10.0),
        comparison.ShotRow("s", 2, "analysis.json", club_speed_status="estimated",
                           radar_club_difference=0.30, mic_difference_us=20.0),
        comparison.ShotRow("s", 3, "analysis.json", club_speed_status="measured",
                           radar_club_difference=-0.03),
        comparison.ShotRow("s", 4, "analysis.json", ball_speed_status="estimated",
                           radar_ball_difference=0.05),
    ]  # fmt: skip
    session = comparison.SessionRows("s", False, rows)
    summary = {(r.session, r.quantity): r for r in comparison.summarise([session])}
    for name in ("s", "all"):
        club = summary[(name, "radar_club_difference")]
        assert (club.n, club.n_estimated, club.min, club.max) == (2, 1, -0.03, 0.01)
        assert club.mean == pytest.approx(-0.01)
        ball = summary[(name, "radar_ball_difference")]
        assert (ball.n, ball.n_estimated, ball.mean) == (0, 1, None)
        mic = summary[(name, "mic_difference_us")]
        assert (mic.n, mic.n_estimated, mic.mean) == (2, 0, 15.0)
    text = comparison.summary_csv(summary.values())
    assert text.splitlines()[0].split(",")[4:6] == ["n", "n_estimated"]
    html_text = comparison.report_html([session], list(summary.values()))
    assert "Estimated, left out" in html_text


def test_a_note_of_a_file_that_cannot_be_read_has_no_path(
    sessions: list[Path], tmp_path: Path
) -> None:
    """Finding D1: the note has the file name and the type of the error only. The error text
    of the reader has the full path (``ValueError: <path>: not a flopshot-analysis file``)."""
    folder = _copy(sessions[0], tmp_path / "copy")
    r1, r2 = _records(folder)
    (r1 / "analysis_2.json").write_text("{not json", encoding="utf-8")
    (r2 / "analysis_2.json").write_text('{"format": "other"}', encoding="utf-8")
    out = tmp_path / "out"
    assert _run([str(folder), "--out", str(out), "--utc", UTC], folder) == EXIT_OK
    _, (row1, row2) = _read_csv(out / SHOTS_CSV)
    assert row1["analysis_file"] == row2["analysis_file"] == "analysis.json"
    assert "analysis_2.json cannot be read (JSONDecodeError)" in row1["note"].split("; ")
    assert "analysis_2.json cannot be read (ValueError)" in row2["note"].split("; ")
    for name in (SHOTS_CSV, REPORT_HTML):
        text = (out / name).read_text(encoding="utf-8-sig")
        for form in (str(tmp_path), repr(str(tmp_path))[1:-1], tmp_path.as_posix()):
            assert form not in text


def test_a_session_name_that_the_output_cannot_encode_gives_no_error(
    sessions: list[Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Finding D2: the output redirected to a file in the code page cp1252 and a session folder
    name outside it: the command writes an escape, not a traceback."""
    folder = Path(shutil.copytree(sessions[0], tmp_path / "セッション-ā"))
    buffer = io.BytesIO()
    stdout = io.TextIOWrapper(buffer, encoding="cp1252")
    stderr = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    monkeypatch.setattr("sys.stdout", stdout)
    monkeypatch.setattr("sys.stderr", stderr)
    out = tmp_path / "out"
    assert _run([str(folder), "--out", str(out), "--utc", UTC], folder) == EXIT_OK
    stdout.flush()
    assert b"\\u30bb" in buffer.getvalue()
    _, rows = _read_csv(out / SHOTS_CSV)
    assert {r["session"] for r in rows} == {folder.name}


def test_the_median_is_not_the_mean() -> None:
    row = comparison.summary_row("s", 3, 3, "mic_difference_us", [1.0, 2.0, 6.0])
    assert (row.mean, row.median) == (3.0, 2.0)


def test_the_chart_escapes_each_text() -> None:
    """The HTML text: a parser reads the content of ``<title>`` as text."""
    texts = ['<b>title"&', '<i>tip"&', '<u>x"&', '<s>y"&']
    chart = comparison.equal_values_svg(
        texts[0], [("club", 1.0, 2.0, texts[1])], texts[2], texts[3]
    )
    for text in texts:
        assert html.escape(text) in chart and text not in chart


def test_a_summary_of_one_value_has_no_standard_deviation() -> None:
    row = comparison.summary_row("s", 3, 2, "mic_difference_us", [-12.5])
    assert (row.n, row.mean, row.sd, row.median, row.p95_abs, row.min, row.max) == (
        1,
        -12.5,
        None,
        -12.5,
        12.5,
        -12.5,
        -12.5,
    )


def test_the_mic_distance_changes_only_the_values_that_the_report_calculates(
    hand_set: dict, tmp_path: Path
) -> None:
    folder = hand_set["folder"]
    out = tmp_path / "out"
    args = [str(folder), "--out", str(out), "--mic-distance-m", "2", "--utc", UTC]
    assert _run(args, folder) == EXIT_OK
    _, (row1, row2) = _read_csv(out / SHOTS_CSV)
    delay = 2e6 / 343.0
    assert (row1["mic_distance_m"], row1["mic_distance_source"]) == ("2", "given")
    assert _close(row1["sound_delay_us"], delay)
    assert _close(row1["mic_difference_us"], delay - 2900.0)
    assert row2["mic_difference_us"] == "123"  # the value of the analysis stays


def test_the_html_shows_the_charts_and_has_no_script(hand_set: dict, tmp_path: Path) -> None:
    folder = hand_set["folder"]
    out = tmp_path / "out"
    assert _run([str(folder), "--out", str(out), "--utc", UTC], folder) == EXIT_OK
    text = (out / REPORT_HTML).read_text(encoding="utf-8")
    assert "<script" not in text.lower() and "<link" not in text.lower()
    assert "src=" not in text and "href=" not in text
    assert text.count("<svg") == 2
    assert text.count('<circle class="club"') == 2 + 2  # 2 in the scatter, 2 in the strip
    assert "equal values" in text
    assert ".viz-root" in text and "prefers-color-scheme: dark" in text
    assert "No shot record has a radar value" not in text


# ---------------------------------------------------------------- records and files


def test_a_record_without_an_analysis_result_gives_a_note_and_exit_1(
    sessions: list[Path], tmp_path: Path
) -> None:
    folder = _copy(sessions[0], tmp_path / "copy")
    r1, r2 = _records(folder)
    (r2 / "analysis.json").unlink()
    out = tmp_path / "out"
    assert _run([str(folder), "--out", str(out), "--utc", UTC], folder) == EXIT_NO_RESULT
    _, (row1, row2) = _read_csv(out / SHOTS_CSV)
    assert row1["analysis_file"] == "analysis.json"
    assert row2["analysis_file"] == "" and row2["result"] == ""
    assert row2["note"] == "no analysis result"
    assert row2["mic_us"] == str(_controller(r2)["mic_us"])  # shot.json is still read
    _, summary = _read_csv(out / SUMMARY_CSV)
    assert {(r["shots"], r["with_result"]) for r in summary} == {("2", "1")}
    assert "1 shot record without an analysis result" in (out / REPORT_HTML).read_text(
        encoding="utf-8"
    )


def test_a_result_of_a_later_format_is_not_read_and_the_note_tells_it(
    sessions: list[Path], tmp_path: Path
) -> None:
    folder = _copy(sessions[0], tmp_path / "copy")
    r1, r2 = _records(folder)
    later = {"format": "flopshot-analysis", "format_version": 2, "analysis_version": "9.0.0"}
    # Record 1: only a file of a later format. Record 2: analysis.json and a later file.
    (r1 / "analysis.json").write_text(json.dumps(later), encoding="utf-8")
    (r2 / "analysis_2.json").write_text(json.dumps(later), encoding="utf-8")
    out = tmp_path / "out"
    assert _run([str(folder), "--out", str(out), "--utc", UTC], folder) == EXIT_NO_RESULT
    _, (row1, row2) = _read_csv(out / SHOTS_CSV)
    notes1 = row1["note"].split("; ")
    assert row1["analysis_file"] == "" and notes1[0] == "no analysis result"
    assert any(n.startswith("later format: analysis.json") for n in notes1)
    assert row2["analysis_file"] == "analysis.json"
    assert any(n.startswith("later format: analysis_2.json") for n in row2["note"].split("; "))
    assert str(tmp_path) not in (out / SHOTS_CSV).read_text(encoding="utf-8")


def test_a_result_that_does_not_agree_with_the_format_is_not_used(
    sessions: list[Path], tmp_path: Path
) -> None:
    folder = _copy(sessions[0], tmp_path / "copy")
    r1, _ = _records(folder)
    data = read_analysis_file(r1 / "analysis.json")
    data["result"] = "ok"  # the values give "failed"
    (r1 / "analysis.json").write_text(json.dumps(data), encoding="utf-8")
    out = tmp_path / "out"
    assert _run([str(folder), "--out", str(out), "--utc", UTC], folder) == EXIT_NO_RESULT
    _, (row1, _row2) = _read_csv(out / SHOTS_CSV)
    assert row1["analysis_file"] == ""
    assert "analysis.json does not agree with the format: result" in row1["note"]


def test_two_sessions_in_one_call_give_sorted_rows_and_the_rows_of_all(
    sessions: list[Path], tmp_path: Path
) -> None:
    out = tmp_path / "out"
    args = [str(sessions[1]), str(sessions[0]), "--out", str(out), "--utc", UTC]
    assert _run(args, *sessions) == EXIT_OK
    _, rows = _read_csv(out / SHOTS_CSV)
    assert [(r["session"], r["record"]) for r in rows] == [
        (sessions[0].name, "1"),
        (sessions[0].name, "2"),
        (sessions[1].name, "1"),
        (sessions[1].name, "2"),
    ]
    _, summary = _read_csv(out / SUMMARY_CSV)
    assert [r["session"] for r in summary] == (
        [sessions[0].name] * 4 + [sessions[1].name] * 4 + ["all"] * 4
    )
    assert {r["shots"] for r in summary if r["session"] == "all"} == {"4"}


def test_two_runs_with_utc_give_the_same_bytes(sessions: list[Path], tmp_path: Path) -> None:
    a, b = tmp_path / "a", tmp_path / "b"
    assert _run([*map(str, sessions), "--out", str(a), "--utc", UTC], *sessions) == EXIT_OK
    time.sleep(1.1)  # a computer time in the files would now differ
    args = [*map(str, reversed(sessions)), "--out", str(b), "--utc", UTC]
    assert _run(args, *sessions) == EXIT_OK
    for name in (SHOTS_CSV, SUMMARY_CSV, REPORT_HTML):
        assert (a / name).read_bytes() == (b / name).read_bytes(), name
        assert str(tmp_path) not in (a / name).read_text(encoding="utf-8")
    page = (a / REPORT_HTML).read_text(encoding="utf-8")
    assert "Made 2026-12-12T10:00:00Z (UTC)" in page  # finding D7e: no ".000000"
    assert ".000000" not in page


def test_the_default_report_folder_is_comparison_in_the_current_folder(
    sessions: list[Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    assert _run([str(sessions[0])], sessions[0]) == EXIT_OK
    assert sorted(p.name for p in (tmp_path / "comparison").iterdir()) == sorted(
        [SHOTS_CSV, SUMMARY_CSV, REPORT_HTML]
    )


# ---------------------------------------------------------------- exit codes


@pytest.mark.parametrize(
    "extra",
    [
        ["--mic-distance-m", "-1"],
        ["--mic-distance-m", "nan"],
        ["--mic-distance-m", "one"],
        ["--utc", "yesterday"],
        ["--utc", "2026-12-12T10:00:00"],  # no time zone
        ["--unknown"],
    ],
)
def test_a_bad_argument_gives_exit_2(sessions: list[Path], tmp_path: Path, extra: list) -> None:
    out = tmp_path / "out"
    assert _run([str(sessions[0]), "--out", str(out), *extra], sessions[0]) == EXIT_BAD_ARGUMENT
    assert not out.exists()


def test_no_session_gives_exit_2() -> None:
    assert main([]) == EXIT_BAD_ARGUMENT


@pytest.mark.parametrize("inside", ["", "records", "records/0001_shot/report"])
def test_an_out_folder_in_a_session_folder_is_refused(
    sessions: list[Path], tmp_path: Path, inside: str
) -> None:
    """The report never writes into a session folder: also not into another session that the
    call does not name."""
    folder = _copy(sessions[0], tmp_path / "copy")
    out = folder / inside if inside else folder
    assert _run([str(sessions[1]), "--out", str(out)], folder, sessions[1]) == EXIT_BAD_ARGUMENT
    assert not (out / SHOTS_CSV).exists()


def test_two_session_folders_with_the_same_name_are_refused(
    sessions: list[Path], tmp_path: Path
) -> None:
    other = _copy(sessions[0], tmp_path / "copy")
    args = [str(sessions[0]), str(other), "--out", str(tmp_path / "out")]
    assert _run(args, sessions[0], other) == EXIT_BAD_ARGUMENT
    # The same folder two times counts one time.
    args = [str(sessions[0]), str(sessions[0]), "--out", str(tmp_path / "out")]
    assert _run(args, sessions[0]) == EXIT_OK


@pytest.mark.parametrize("case", ["missing", "no_session_json", "partial"])
def test_a_session_folder_that_cannot_be_read_gives_exit_3(
    sessions: list[Path], tmp_path: Path, case: str
) -> None:
    bad = tmp_path / ("x.partial" if case == "partial" else "bad")
    if case != "missing":
        bad.mkdir()
    out = tmp_path / "out"
    assert _run([str(sessions[0]), str(bad), "--out", str(out)], sessions[0]) == EXIT_SESSION
    assert not out.exists()


# ---------------------------------------------------------------- the module and the command


def test_the_module_has_no_import_of_the_analysis_and_no_truth_text() -> None:
    """The source of the module (finding D3): no import statement of the analysis, the
    benchmark or the generator, and no text "truth" outside the docstrings. This does not
    check the process: ``flopshot.dataset`` and ``core.checks`` load the analysis package."""
    source = Path(comparison.__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            imported.add(node.module or "")
    for name in imported:
        assert not name.startswith(("flopshot.analysis", "flopshot.benchmark", "flopshot.synth"))
    docs = {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Expr)}
    strings = [
        n.value
        for n in ast.walk(tree)
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs
    ]
    assert strings and not any("truth" in s for s in strings)


def test_the_defaults_are_the_constants_of_the_app() -> None:
    assert comparison.build_parser().parse_args(["s"]).mic_distance_m is None
    assert MicDistances().of(None) == MicDistance(MIC_DISTANCE_M, "default")
    assert MIC_DISTANCE_M == 1.0
    assert comparison.sound_delay_us(1.0) == pytest.approx(1e6 / SPEED_OF_SOUND_M_S)
    assert comparison.build_parser().parse_args(["s"]).out == Path("comparison")


def test_the_command_line_is_in_pyproject() -> None:
    """The console script (it is installed by the package install; in CI)."""
    lines = (Path(__file__).resolve().parents[1] / "pyproject.toml").read_text().splitlines()
    k = lines.index('flopshot-opengolfsim-send = "flopshot.output.session_send:main"')
    assert lines[k + 1] == 'flopshot-compare = "flopshot.dataset.comparison:main"'


def test_a_controller_time_keeps_its_full_value_in_the_csv() -> None:
    assert comparison.fmt_time(3_600_002_720.0) == "3600002720"
    assert comparison.fmt_time(29_999_804.54) == "29999804.5"
    assert comparison.fmt(29_999_804.54) == "2.99998e+07"
    assert comparison.fmt_time(None) == comparison.fmt(None) == ""


class _NoKeys:
    def get(self, timeout: float) -> str | None:
        time.sleep(timeout)
        return None


def test_a_session_recorded_with_the_simulated_controller_and_analysed(tmp_path: Path) -> None:
    """Complete when (contract part D): record with ``flopshot-record --sim`` (the simulated
    controller and the test cameras; no serial port, no camera), analyse with
    ``flopshot-analyse``, then compare: exit 0 and the files are written."""
    from flopshot.runner import cli as runner

    data_root = tmp_path / "data"
    args = ["--sim", "--every", "0.6", "--seconds", "2.2", "--no-live-analysis"]
    assert runner.main([*args, "--data-root", str(data_root)], keys=_NoKeys()) == 0
    folder = session_folder(data_root)
    shots = [r for r in read_session(folder).records if r.kind == "shot"]
    assert shots, "the simulated session has no shot record"
    assert analyse([str(folder), "--utc", UTC]) == 0
    out = tmp_path / "out"
    assert _run([str(folder), "--out", str(out), "--utc", UTC], folder) == EXIT_OK
    _, rows = _read_csv(out / SHOTS_CSV)
    assert len(rows) == len(shots)
    assert all(r["analysis_file"] == "analysis.json" for r in rows)
    assert all(r["first_flash_us"] != "" for r in rows)
    assert "<script" not in (out / REPORT_HTML).read_text(encoding="utf-8").lower()
