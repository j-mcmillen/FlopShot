"""The command ``flopshot-analyse`` (task V4-T6, issue #88; vision-design.md section 12.4; shot
record format, sections 12.1 and 12.2).

"Complete when" of the issue: the command writes an ``analysis.json`` for each record of a
synthetic session. The session of these tests: 3 full swings written by ``flopshot.synth`` with
small images (scale 0.5, 640 x 400). Each test works on a copy. The tests that only read the
result of one run of the command share that run (``analysed``).
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import shutil
import subprocess
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from radar_signal import acceptance_case

from flopshot.analysis import cli
from flopshot.analysis import pipeline as pipeline_module
from flopshot.analysis.pipeline import record_input
from flopshot.analysis.result import current_versions
from flopshot.analysis.types import SHOT_KEYS
from flopshot.storage import names
from flopshot.storage.lock import LOCK_FILE, SessionLock
from flopshot.storage.reader import read_session, read_shot
from flopshot.storage.results import analysis_files, check_analysis_object, read_analysis_file
from flopshot.synth.calibration import SyntheticCalibrationProvider
from flopshot.synth.cli import full_swing_session
from flopshot.synth.session import write_session

SHOTS = 3
UTC = "2026-12-11T10:00:00.000000Z"
HOST = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def made(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("analyse-made")
    session = write_session(
        full_swing_session(seed=31, shots=SHOTS, scale=0.5, distance_m=0.6, name="replay"), root
    )
    return session.folder


@pytest.fixture
def session(made: Path, tmp_path: Path) -> Path:
    """A copy of the session: a test can write into it."""
    target = tmp_path / "data" / made.name
    shutil.copytree(made, target, ignore=shutil.ignore_patterns(LOCK_FILE))
    return target


@dataclass(frozen=True)
class Analysed:
    """One run of the command on a copy of the session (the tests only read it)."""

    folder: Path
    #: The snapshot of the copy before the run.
    before: dict[str, str]
    exit_code: int
    out: str


@pytest.fixture(scope="module")
def analysed(made: Path, tmp_path_factory: pytest.TempPathFactory) -> Analysed:
    target = tmp_path_factory.mktemp("analysed") / made.name
    shutil.copytree(made, target, ignore=shutil.ignore_patterns(LOCK_FILE))
    before = _snapshot(target)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = _run(target)
    return Analysed(target, before, code, out.getvalue())


@pytest.fixture
def analysed_session(analysed: Analysed, tmp_path: Path) -> Path:
    """A copy of the session after one run of the command: a test can write into it."""
    assert analysed.exit_code == cli.EXIT_OK
    target = tmp_path / "data" / analysed.folder.name
    shutil.copytree(analysed.folder, target, ignore=shutil.ignore_patterns(LOCK_FILE))
    return target


def _records(folder: Path) -> list[Path]:
    return sorted((folder / names.RECORDS_DIR).iterdir())


def _snapshot(folder: Path) -> dict[str, str]:
    """The SHA-256 of each file of the session folder, by its relative path. The lock file is
    not data (a reader ignores it, shot record format section 6.1), and a locked byte cannot be
    read on Windows: it is not in the snapshot."""
    return {
        p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(folder.rglob("*"))
        if p.is_file() and p.name != LOCK_FILE
    }


def _run(folder: Path, *extra: str) -> int:
    return cli.main([str(folder), "--utc", UTC, *extra])


def _strict_json(path: Path) -> Any:
    def refuse(text: str) -> Any:
        raise AssertionError(f"{path.name}: {text} in the file")

    return json.loads(path.read_text(encoding="utf-8"), parse_constant=refuse)


# ---------------------------------------------------------------- the "Complete when"


def test_the_command_writes_an_analysis_json_for_each_record_of_a_synthetic_session(
    analysed: Analysed,
) -> None:
    session = analysed.folder
    assert analysed.exit_code == cli.EXIT_OK
    out = analysed.out
    assert "Calibration: synthetic" in out
    assert f"{SHOTS} shot record(s): {SHOTS} written" in out
    records = _records(session)
    assert len(records) == SHOTS
    for number, folder in enumerate(records, start=1):
        assert [(r, p.name) for r, p in analysis_files(folder)] == [(1, "analysis.json")]
        data = read_analysis_file(folder / "analysis.json")
        assert data["origin"] == "replay" and data["run"] == 1 and data["record"] == number
        assert data["created_utc"] == UTC
        assert f"record {number:04d}: analysis.json: result {data['result']}" in out
    assert not list(session.rglob("*.tmp"))


def test_each_file_agrees_with_section_12_field_by_field(analysed: Analysed) -> None:
    session = analysed.folder
    assert analysed.exit_code == cli.EXIT_OK
    session_id = json.loads((session / names.SESSION_JSON).read_text(encoding="utf-8"))[
        "session_id"
    ]
    for folder in _records(session):
        data = _strict_json(folder / "analysis.json")
        assert check_analysis_object(data) == []
        assert data["format"] == "flopshot-analysis" and data["format_version"] == 1
        assert data["session_id"] == session_id
        assert {k: data[k] for k in ("analysis_version", "settings_version", "detector")} == {
            k: current_versions()[k] for k in ("analysis_version", "settings_version", "detector")
        }
        # The calibration came from the synthetic session: the identifiers tell it.
        assert data["calibration_id"] == "synthetic"
        assert data["session_calibration_id"] == "synthetic"
        assert data["level_reference"] == "mat"
        assert list(data["shot"]) == list(SHOT_KEYS)
        # The analysis found the ball: the ball speed and the VLA have values.
        assert data["result"] in ("ok", "partial")
        assert data["shot"]["ball_speed_mps"]["status"] != "none"
        assert data["shot"]["spin_rate_rpm"]["method"] == "model"
        # Two cameras, or one camera when fewer than 2 flashes have a stereo pair (12.8).
        assert data["cameras_used"] in (["a", "b"], ["a"], ["b"])
        assert isinstance(data["times"]["duration_ms"], int)
        assert data["times"]["duration_ms"] >= 0


def test_no_nan_or_infinity_in_the_files(analysed: Analysed) -> None:
    session = analysed.folder
    assert analysed.exit_code == cli.EXIT_OK
    for folder in _records(session):
        text = (folder / "analysis.json").read_text(encoding="utf-8")
        assert "NaN" not in text and "Infinity" not in text
        _strict_json(folder / "analysis.json")


def test_the_raw_files_do_not_change(analysed: Analysed) -> None:
    session, before = analysed.folder, analysed.before
    assert analysed.exit_code == cli.EXIT_OK
    after = _snapshot(session)
    # Each file that was there has the same bytes.
    assert {k: after[k] for k in before} == before
    # The new files: one result in each record. The lock file stays (section 6.1).
    added = sorted(set(after) - set(before))
    assert added == [f"records/{p.name}/analysis.json" for p in _records(session)]
    assert (session / LOCK_FILE).is_file()


# ---------------------------------------------------------------- the session lock


def test_a_session_that_an_app_has_open_is_refused(
    session: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    lock = SessionLock.acquire(session)
    try:
        before = _snapshot(session)
        assert _run(session) == cli.EXIT_SESSION
    finally:
        lock.release()
    err = capsys.readouterr().err
    assert "in use" in err and "writes nothing" in err
    assert _snapshot(session) == before
    # After the app closes the session, the command can write.
    assert _run(session) == cli.EXIT_OK


def test_the_command_holds_the_lock_while_it_writes(
    session: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[bool] = []
    real = cli.write_analysis_file

    def spy(record_dir: Path, build: Any, **kw: Any) -> Any:
        try:
            SessionLock.acquire(session).release()
            seen.append(False)
        except cli.SessionInUseError:
            seen.append(True)
        return real(record_dir, build, **kw)

    monkeypatch.setattr(cli, "write_analysis_file", spy)
    assert _run(session) == cli.EXIT_OK
    assert seen == [True] * SHOTS
    SessionLock.acquire(session).release()  # released at the end


# ---------------------------------------------------------------- the rule for a newer analysis


def test_a_second_run_without_a_newer_version_changes_nothing(
    analysed_session: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    session = analysed_session  # the first run is done
    first = _snapshot(session)
    capsys.readouterr()
    assert cli.main([str(session)]) == cli.EXIT_OK
    out = capsys.readouterr().out
    assert _snapshot(session) == first
    assert out.count("not analysed again: analysis.json has the same versions") == SHOTS
    assert f"0 written, {SHOTS} not analysed again" in out


def test_a_newer_analysis_version_adds_a_file_and_keeps_the_earlier_result(
    analysed_session: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    session = analysed_session  # the first run is done
    first = _snapshot(session)
    monkeypatch.setattr(pipeline_module, "ANALYSIS_VERSION", "0.99.0")
    capsys.readouterr()
    assert _run(session) == cli.EXIT_OK
    out = capsys.readouterr().out
    after = _snapshot(session)
    assert {k: after[k] for k in first} == first  # analysis.json does not change
    for folder in _records(session):
        assert [r for r, _p in analysis_files(folder)] == [1, 2]
        newer = read_analysis_file(folder / "analysis_2.json")
        assert newer["run"] == 2 and newer["analysis_version"] == "0.99.0"
        assert newer["origin"] == "replay"
        assert check_analysis_object(newer) == []
        assert read_analysis_file(folder / "analysis.json")["analysis_version"] != "0.99.0"
    assert out.count("analysis_2.json (newer analysis)") == SHOTS

    # The older version again: a newer result exists, thus no file (section 12.2).
    monkeypatch.undo()
    snap = _snapshot(session)
    capsys.readouterr()
    assert _run(session) == cli.EXIT_OK
    assert _snapshot(session) == snap
    assert capsys.readouterr().out.count("is from a newer analysis (0.99.0)") == SHOTS


def test_force_adds_a_result_with_the_next_number(session: Path) -> None:
    assert _run(session, "--records", "2") == cli.EXIT_OK
    first = _snapshot(session)
    assert _run(session, "--records", "2", "--force") == cli.EXIT_OK
    after = _snapshot(session)
    assert {k: after[k] for k in first} == first
    folder = _records(session)[1]
    assert [r for r, _p in analysis_files(folder)] == [1, 2]
    assert read_analysis_file(folder / "analysis_2.json")["run"] == 2


def test_a_live_result_of_the_same_version_is_not_analysed_again(session: Path) -> None:
    folder = _records(session)[0]
    assert _run(session, "--records", "1") == cli.EXIT_OK
    data = read_analysis_file(folder / "analysis.json")
    # Make it a live result (as the app writes it): the origin does not count for the rule.
    data["origin"] = "live"
    (folder / "analysis.json").unlink()
    (folder / "analysis.json").write_text(json.dumps(data), encoding="utf-8")
    assert _run(session, "--records", "1") == cli.EXIT_OK
    assert [r for r, _p in analysis_files(folder)] == [1]


# ---------------------------------------------------------------- bad records and other kinds


def test_a_broken_record_does_not_stop_the_others(
    session: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    records = _records(session)
    # Record 2: shot.json is damaged. Record 3: the analysis stops with an exception.
    (records[1] / names.SHOT_JSON).write_text("{not json", encoding="utf-8")
    real = cli.analyse_record

    def analyse(inp: Any, detector: Any = None) -> Any:
        if inp.record.number == 3:
            raise RuntimeError("a bug in a step")
        return real(inp, detector)

    monkeypatch.setattr(cli, "analyse_record", analyse)
    assert _run(session) == cli.EXIT_RECORD_ERROR
    out = capsys.readouterr().out
    good = read_analysis_file(records[0] / "analysis.json")
    assert good["result"] in ("ok", "partial")
    unreadable = read_analysis_file(records[1] / "analysis.json")
    assert unreadable["result"] == "failed"
    assert unreadable["error"].startswith("The record cannot be read:")
    assert unreadable["record"] == 2
    stopped = read_analysis_file(records[2] / "analysis.json")
    assert stopped["result"] == "failed"
    assert stopped["error"] == ("The analysis stopped with an error: RuntimeError: a bug in a step")
    for folder in records:
        assert check_analysis_object(read_analysis_file(folder / "analysis.json")) == []
    assert "1 written, 0 not analysed again, 2 failed with an error" in out


def test_a_record_folder_that_cannot_be_listed_does_not_stop_the_run(
    session: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    records = _records(session)
    real = cli.decide

    def decide(record_dir: Path, versions: Any, **kw: Any) -> Any:
        if Path(record_dir).name == records[1].name:
            raise PermissionError(13, "Access is denied", str(record_dir))
        return real(record_dir, versions, **kw)

    monkeypatch.setattr(cli, "decide", decide)
    assert _run(session) == cli.EXIT_RECORD_ERROR
    captured = capsys.readouterr()
    # The other records are analysed and written; record 2 gets no file.
    assert [bool(analysis_files(f)) for f in records] == [True, False, True]
    assert "record 0002: no result written: PermissionError:" in captured.out
    assert "record 0003: analysis.json" in captured.out
    # The summary follows, with the record in the count of "not written".
    assert f"Session {session.name}: {SHOTS} shot record(s): 2 written" in captured.out
    assert "1 not written" in captured.out
    assert "Traceback" not in captured.out + captured.err
    SessionLock.acquire(session).release()  # the lock is released


def test_an_error_is_one_line_and_debug_shows_the_traceback(
    session: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def analyse(inp: Any, detector: Any = None) -> Any:
        raise RuntimeError("a bug in a step")

    monkeypatch.setattr(cli, "analyse_record", analyse)
    assert _run(session, "--records", "1") == cli.EXIT_RECORD_ERROR
    captured = capsys.readouterr()
    assert "Traceback" not in captured.out + captured.err
    line = next(x for x in captured.out.splitlines() if x.startswith("record 0001"))
    assert "RuntimeError: a bug in a step" in line

    assert _run(session, "--records", "2", "--debug") == cli.EXIT_RECORD_ERROR
    captured = capsys.readouterr()
    assert "Traceback" in captured.err and "RuntimeError: a bug in a step" in captured.err


def test_ctrl_c_releases_the_lock_and_exits_with_130(
    session: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    real = cli.analyse_record

    def analyse(inp: Any, detector: Any = None) -> Any:
        if inp.record.number == 2:
            raise KeyboardInterrupt
        return real(inp, detector)

    monkeypatch.setattr(cli, "analyse_record", analyse)
    assert _run(session) == cli.EXIT_INTERRUPTED == 130
    captured = capsys.readouterr()
    assert "Traceback" not in captured.out + captured.err
    assert [x for x in captured.err.splitlines() if x] == [
        f"{cli.PROG}: stopped (Ctrl-C). The results written so far stay."
    ]
    # Record 1 was written before; record 2 and 3 have no file; the lock is released.
    assert [bool(analysis_files(f)) for f in _records(session)] == [True, False, False]
    SessionLock.acquire(session).release()


def test_force_writes_no_file_when_a_result_of_a_newer_analysis_exists(
    session: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(pipeline_module, "ANALYSIS_VERSION", "0.99.0")
    assert _run(session, "--records", "1") == cli.EXIT_OK
    monkeypatch.undo()
    snap = _snapshot(session)
    capsys.readouterr()
    assert _run(session, "--records", "1", "--force") == cli.EXIT_OK
    assert _snapshot(session) == snap
    out = capsys.readouterr().out
    assert "is from a newer analysis (0.99.0)" in out and "also with --force" in out


def test_a_zero_byte_png_loses_only_that_camera(
    session: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = _records(session)[0]
    (folder / "cam_b_0.png").write_bytes(b"")
    assert _run(session, "--records", "1") == cli.EXIT_OK
    data = read_analysis_file(folder / "analysis.json")
    assert check_analysis_object(data) == []
    # The record stays analysable with camera A (section 12.8).
    assert data["result"] in ("ok", "partial")
    assert data["cameras_used"] == ["a"]
    assert data["cameras"]["b"]["frames"] == []


def _write_physical_radar(folder: Path, *, ball_speed_factor: float) -> None:
    """Give the record a physical radar signal (``radar_signal.py``). The synthetic session has
    only a simple signal, which gives no radar speed. The ball of the signal has the true speed
    of the record x ``ball_speed_factor``. Only this test helper reads ``truth.json``."""
    truth = json.loads((folder / names.TRUTH_JSON).read_text(encoding="utf-8"))
    case = acceptance_case(
        "study",
        0.6,
        4,
        artefacts=False,
        club_speed_mps=truth["shot"]["club_speed_mps"] * ball_speed_factor,
        smash=truth["shot"]["ball_speed_mps"] / truth["shot"]["club_speed_mps"],
    )
    np.save(folder / names.RADAR_NPY, case.samples.astype("<i4"))
    path = folder / names.SHOT_JSON
    data = json.loads(path.read_text(encoding="utf-8"))
    first_us = round(case.first_us + truth["times"]["launch_us"] - case.impact_us)
    data["radar"].update(first_us=first_us, n=len(case.samples), fs=int(case.fs))
    path.write_text(json.dumps(data), encoding="utf-8")


def _analyse_first(session: Path) -> dict[str, Any]:
    """Analyse record 1 again and give the result file, which must be correct."""
    path = _records(session)[0] / "analysis.json"
    path.unlink(missing_ok=True)
    assert _run(session, "--records", "1") == cli.EXIT_OK
    data = read_analysis_file(path)
    assert check_analysis_object(data) == []
    return data


def _reader_warnings(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.name == "flopshot.storage.reader"]


def test_a_missing_radar_npy_loses_only_the_radar_values(session: Path) -> None:
    # Issue #244, item 5: the result was "failed" (the record could not be read).
    folder = _records(session)[0]
    _write_physical_radar(folder, ball_speed_factor=1.0)
    whole = _analyse_first(session)
    assert {value["status"] for value in whole["radar"].values()} == {"measured"}
    assert whole["comparison"]["radar_ball_difference"] < 0.02
    (folder / names.RADAR_NPY).unlink()
    record = read_shot(folder)
    inp = record_input(read_session(session), folder, record, SyntheticCalibrationProvider())
    assert inp.radar is None
    data = _analyse_first(session)
    assert data["result"] == whole["result"] and data["result"] in ("ok", "partial")
    assert data["shot"] == whole["shot"]
    assert data["shot"]["ball_speed_mps"]["value"] is not None
    assert {value["status"] for value in data["radar"].values()} == {"none"}
    assert data["comparison"] == {"radar_ball_difference": None, "radar_club_difference": None}


def test_known_limit_only_the_log_tells_that_a_radar_that_disagrees_is_lost(
    session: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A known limit (issue #244), not a wanted behaviour. A radar that disagrees with the images
    makes the ball speed ``estimated``. When ``radar.npy`` is missing, this check cannot run, and
    the ball speed looks better than it is. ``analysis.json`` does not tell that the file is lost:
    only the warning of the reader in the log tells it."""
    folder = _records(session)[0]
    _write_physical_radar(folder, ball_speed_factor=0.8)
    whole = _analyse_first(session)
    assert "radar_disagrees" in [flag["name"] for flag in whole["quality"]["flags"]]
    assert whole["shot"]["ball_speed_mps"]["status"] == "estimated"
    assert _reader_warnings(caplog) == []
    (folder / names.RADAR_NPY).unlink()
    data = _analyse_first(session)
    assert "radar_disagrees" not in [flag["name"] for flag in data["quality"]["flags"]]
    speed = data["shot"]["ball_speed_mps"]
    assert speed["confidence"] > whole["shot"]["ball_speed_mps"]["confidence"]
    assert speed["value"] == whole["shot"]["ball_speed_mps"]["value"]
    assert data["error"] is None
    assert _reader_warnings(caplog) == ["0001_shot: the file radar.npy is missing; ignored"]


def test_a_missed_shot_record_and_a_partial_folder_get_no_result(
    session: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    records_dir = session / names.RECORDS_DIR
    missed = records_dir / "0004_missed"
    missed.mkdir()
    (missed / names.MISSED_JSON).write_text('{"format": "flopshot-record"}', encoding="utf-8")
    partial = records_dir / "0005_shot.partial"
    shutil.copytree(_records(session)[0], partial)
    assert _run(session) == cli.EXIT_OK
    out = capsys.readouterr().out
    assert analysis_files(missed) == [] and analysis_files(partial) == []
    assert "record 0004: missed-shot record: no analysis" in out
    assert "1 missed-shot record(s): no analysis. 1 .partial folder(s) ignored." in out


def test_records_selects_records(session: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert _run(session, "--records", "2,9") == cli.EXIT_OK
    out = capsys.readouterr().out
    assert [bool(analysis_files(f)) for f in _records(session)] == [False, True, False]
    assert "Not in the session: 9." in out


# ---------------------------------------------------------------- calibration


def _make_real(folder: Path) -> None:
    """Remove the synthetic mark: the session is then a session of real shots for the
    command (shot record format, section 6.1)."""
    path = folder / names.SESSION_JSON
    data = json.loads(path.read_text(encoding="utf-8"))
    del data["synthetic"]
    path.write_text(json.dumps(data, indent=1), encoding="utf-8")


def test_a_real_session_without_calibration_is_analysed_without_calibration(
    session: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _make_real(session)
    assert _run(session) == cli.EXIT_OK
    out = capsys.readouterr().out
    assert "Calibration: none" in out
    for folder in _records(session):
        data = read_analysis_file(folder / "analysis.json")
        assert check_analysis_object(data) == []
        assert data["calibration_id"] is None and data["session_calibration_id"] is None
        assert data["level_reference"] is None and data["pointing_sigma_deg"] is None
        # Without a session calibration the aim is not known: no HLA (vision design 11.3).
        assert data["shot"]["hla_deg"]["status"] == "none"
    # The synthetic calibration is refused for a session without the synthetic mark.
    assert _run(session, "--calibration", "synthetic", "--force") == cli.EXIT_SESSION


def test_the_calibration_none_can_be_selected_for_a_synthetic_session(session: Path) -> None:
    assert _run(session, "--calibration", "none", "--records", "1") == cli.EXIT_OK
    data = read_analysis_file(_records(session)[0] / "analysis.json")
    assert data["calibration_id"] is None
    assert check_analysis_object(data) == []


def test_the_command_reports_the_microphone_with_the_sound_delay_of_the_session_calibration(
    session: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Issue #335: the club step gets ``mic_us`` minus the sound delay of the distance of the
    session calibration (0.6 m), for the reported difference. With ``--calibration none`` it gets
    no impact time. The flight fit never gets one (the setting ``mic_hint`` is off)."""
    seen: list[float | None] = []
    evidence: list[float | None] = []
    real, real_fit = pipeline_module.club, pipeline_module.fit_flight

    def spy(*args: Any, **kwargs: Any) -> Any:
        seen.append(kwargs["mic_impact_us"])
        return real(*args, **kwargs)

    def fit_flight(*args: Any, **kwargs: Any) -> Any:
        evidence.append(kwargs["impact_us"])
        return real_fit(*args, **kwargs)

    monkeypatch.setattr(pipeline_module, "club", spy)
    monkeypatch.setattr(pipeline_module, "fit_flight", fit_flight)
    assert _run(session, "--records", "1") == cli.EXIT_OK
    shot = json.loads((_records(session)[0] / names.SHOT_JSON).read_text(encoding="utf-8"))
    mic_us = shot["controller_record"]["mic_us"]
    assert seen == [pytest.approx(mic_us - 0.6 / 343.0 * 1e6, abs=0.01)]
    times = read_analysis_file(_records(session)[0] / "analysis.json")["times"]
    # One picture with all the flashes: launch times one flash period apart are possible for this
    # fast shot, thus there is no impact time and no difference (issue #627).
    assert times["impact_us"] is None and times["mic_difference_us"] is None
    assert _run(session, "--records", "1", "--calibration", "none", "--force") == cli.EXIT_OK
    assert seen[1:] == [None]
    assert evidence == [None, None]


def test_a_folder_that_is_not_a_session_is_refused(tmp_path: Path) -> None:
    assert cli.main([str(tmp_path)]) == cli.EXIT_SESSION
    with pytest.raises(SystemExit) as exc:
        cli.main([str(tmp_path), "--records", "x"])
    assert exc.value.code == cli.EXIT_BAD_ARGUMENT


def test_parse_records() -> None:
    selection = cli.parse_records("1,4,7-9")
    assert [n for n in range(12) if n in selection] == [1, 4, 7, 8, 9]
    assert selection.count() == 5
    # ASCII digits only: other digits of Unicode (Arabic-Indic, superscript, full width) are
    # refused; a number with more digits than a record number can have is refused.
    for bad in ("0", "3-1", "a", "", "٣", "²", "３", "1-" + "9" * 19):
        with pytest.raises(ValueError):
            cli.parse_records(bad)


def test_a_large_range_does_not_build_each_number() -> None:
    selection = cli.parse_records("1-10000000000,5")
    assert selection.ranges == ((1, 10_000_000_000), (5, 5))
    assert 10_000_000_000 in selection and 10_000_000_001 not in selection
    assert selection.count() == 10_000_000_000
    named, count = selection.missing({1, 2, 4}, 5)
    assert named == [3, 5, 6, 7, 8] and count == 10_000_000_000 - 3


def test_the_summary_names_a_few_missing_numbers_and_a_count(
    session: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _run(session, "--records", "2-10000000000") == cli.EXIT_OK
    out = capsys.readouterr().out
    assert [bool(analysis_files(f)) for f in _records(session)] == [False, True, True]
    assert "Not in the session: 4, 5, 6, 7, 8 and 9999999992 more (9999999997 in all)." in out


# ---------------------------------------------------------------- installation and imports


def test_the_command_is_declared_in_pyproject() -> None:
    data = tomllib.loads((HOST / "pyproject.toml").read_text(encoding="utf-8"))
    assert data["project"]["scripts"]["flopshot-analyse"] == "flopshot.analysis.cli:main"


def test_the_command_is_installed() -> None:
    from importlib.metadata import entry_points

    scripts = {e.name: e.value for e in entry_points(group="console_scripts")}
    assert scripts.get("flopshot-analyse") == "flopshot.analysis.cli:main"


def test_python_m_runs_the_command(session: Path) -> None:
    done = subprocess.run(
        [sys.executable, "-m", "flopshot.analysis.cli", str(session), "--records", "1"],
        check=False,
        capture_output=True,
        text=True,
    )
    assert done.returncode == 0, done.stderr
    assert "record 0001: analysis.json" in done.stdout
    assert (_records(session)[0] / "analysis.json").is_file()
