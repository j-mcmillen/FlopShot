"""The rule for a newer analysis and the checked write of ``flopshot.storage.results`` (task
V4-T6, issue #88; shot record format, section 12.2)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from flopshot.analysis.result import current_versions, failed_json
from flopshot.storage import names
from flopshot.storage import results as results_mod
from flopshot.storage.model import AppInfo
from flopshot.storage.results import (
    FORCED,
    LATER_FORMAT,
    NEW,
    NEWER,
    NOT_KNOWN,
    OLDER,
    UP_TO_DATE,
    BestResult,
    LaterFormatError,
    ResultFile,
    analysis_files,
    analysis_key,
    best_result,
    decide,
    read_analysis_file,
    version_key,
    write_analysis_file,
)

UTC = "2026-12-11T10:00:00.000000Z"
MINE = {
    "analysis_version": "0.1.0",
    "settings_version": "0.5.1",
    "detector": "classic",
    "detector_version": "1.2.0",
}


@pytest.fixture
def record_dir(tmp_path: Path) -> Path:
    folder = tmp_path / "s" / names.RECORDS_DIR / "0001_shot"
    folder.mkdir(parents=True)
    return folder


def _obj(run: int, versions: dict[str, str], origin: str = "replay") -> dict[str, Any]:
    return failed_json(
        "test",
        run,
        origin,
        record_number=1,
        session_id="s",
        created_utc=UTC,
        app=AppInfo("0.1.0"),
        versions=versions,
    )


def _write(folder: Path, versions: dict[str, str], origin: str = "replay") -> int:
    run, _path = write_analysis_file(folder, lambda r: _obj(r, versions, origin), check=True)
    return run


def _with(**changes: str) -> dict[str, str]:
    return {**MINE, **changes}


def test_version_numbers_compare_as_numbers() -> None:
    assert version_key("0.10.0") > version_key("0.9.0")
    assert version_key("1.2") == (1, 2)
    assert version_key("") is None and version_key("1.x") is None and version_key(None) is None
    # A part with more digits than Python changes into a number: not a version number.
    assert version_key("9" * 5000) is None and version_key("0." + "9" * 5000) is None
    assert analysis_key(_with(analysis_version="0.4." + "0" * 10000)) is None
    assert analysis_key(MINE) == ((0, 1, 0), (0, 5, 1), (1, 2, 0))
    assert analysis_key(_with(settings_version="")) is None


def test_a_record_without_a_result_gets_analysis_json(record_dir: Path) -> None:
    assert decide(record_dir, MINE).action == NEW
    assert decide(record_dir, MINE).write


def test_the_same_versions_are_up_to_date_whatever_the_origin(record_dir: Path) -> None:
    _write(record_dir, MINE, origin="live")
    d = decide(record_dir, MINE)
    assert d.action == UP_TO_DATE and not d.write and d.file.run == 1


@pytest.mark.parametrize(
    "older",
    [
        _with(analysis_version="0.0.9"),
        _with(settings_version="0.5.0"),
        _with(detector_version="1.1.9"),
        _with(analysis_version="0.0.0", settings_version="0.0.0", detector_version="0.0.0"),
    ],
)
def test_a_newer_analysis_writes_a_new_file(record_dir: Path, older: dict[str, str]) -> None:
    _write(record_dir, older)
    d = decide(record_dir, MINE)
    assert d.action == NEWER and d.write
    assert _write(record_dir, MINE) == 2
    assert decide(record_dir, MINE).action == UP_TO_DATE


def test_the_analysis_version_decides_before_the_settings_version(record_dir: Path) -> None:
    _write(record_dir, _with(analysis_version="0.0.9", settings_version="9.0.0"))
    assert decide(record_dir, MINE).action == NEWER


def test_an_older_analysis_writes_no_file(record_dir: Path) -> None:
    _write(record_dir, _with(analysis_version="0.2.0"))
    d = decide(record_dir, MINE)
    assert d.action == OLDER and not d.write
    assert d.file.data["analysis_version"] == "0.2.0"


def test_the_newest_of_several_results_decides(record_dir: Path) -> None:
    _write(record_dir, _with(analysis_version="0.0.1"))
    _write(record_dir, MINE)
    _write(record_dir, _with(analysis_version="0.0.5"))
    d = decide(record_dir, MINE)
    assert d.action == UP_TO_DATE and d.file.run == 2


def test_force_gives_a_new_file(record_dir: Path) -> None:
    _write(record_dir, MINE)
    assert decide(record_dir, MINE, force=True).action == FORCED
    assert _write(record_dir, MINE) == 2


def test_the_result_of_the_empty_benchmark_analysis_is_older(record_dir: Path) -> None:
    _write(record_dir, _with(analysis_version="", settings_version="", detector_version=""))
    assert decide(record_dir, MINE).action == NEWER


def test_a_later_format_version_gives_no_file_also_with_force(record_dir: Path) -> None:
    # A newer program wrote the file. This program can be an older analysis, and an older
    # analysis writes outside the record folder (section 12.2): no file, also with force.
    obj = _obj(1, MINE)
    obj["format_version"] = 2
    (record_dir / "analysis.json").write_text(json.dumps(obj), encoding="utf-8")
    d = decide(record_dir, MINE)
    assert d.action == LATER_FORMAT and not d.write and d.file.run == 1
    forced = decide(record_dir, MINE, force=True)
    assert forced.action == LATER_FORMAT and not forced.write


def test_a_version_that_is_not_a_version_number_cannot_be_compared(record_dir: Path) -> None:
    _write(record_dir, _with(analysis_version="dev"))
    assert decide(record_dir, MINE).action == NOT_KNOWN
    # force overrides a comparison that is not possible.
    forced = decide(record_dir, MINE, force=True)
    assert forced.action == FORCED and forced.write


def test_force_overrides_versions_of_this_analysis_that_are_not_version_numbers(
    record_dir: Path,
) -> None:
    _write(record_dir, MINE)
    assert decide(record_dir, _with(settings_version="dev")).action == NOT_KNOWN
    assert decide(record_dir, _with(settings_version="dev"), force=True).action == FORCED


def test_force_gives_no_file_when_a_result_of_a_newer_analysis_exists(record_dir: Path) -> None:
    _write(record_dir, _with(analysis_version="0.2.0"))
    d = decide(record_dir, MINE, force=True)
    assert d.action == OLDER and not d.write
    assert d.file.data["analysis_version"] == "0.2.0"


def test_a_newer_result_decides_before_a_result_that_cannot_be_compared(
    record_dir: Path,
) -> None:
    _write(record_dir, _with(analysis_version="dev"))
    _write(record_dir, _with(analysis_version="0.2.0"))
    for force in (False, True):
        d = decide(record_dir, MINE, force=force)
        assert d.action == OLDER and not d.write and d.file.run == 2


def test_force_does_not_change_a_newer_analysis(record_dir: Path) -> None:
    _write(record_dir, _with(analysis_version="0.0.9"))
    d = decide(record_dir, MINE, force=True)
    assert d.action == NEWER and d.write


def test_a_damaged_file_does_not_count_but_is_listed(record_dir: Path) -> None:
    (record_dir / "analysis.json").write_text("{not json", encoding="utf-8")
    d = decide(record_dir, MINE)
    assert d.action == NEWER and [f.path.name for f in d.unreadable] == ["analysis.json"]
    assert _write(record_dir, MINE) == 2


def test_the_checked_write_refuses_a_bad_object_and_writes_nothing(record_dir: Path) -> None:
    def build(run: int) -> dict[str, Any]:
        obj = _obj(run, MINE)
        obj["shot"]["vla_deg"]["status"] = "good"
        return obj

    with pytest.raises(ValueError, match="shot.vla_deg.status"):
        write_analysis_file(record_dir, build, check=True)
    assert analysis_files(record_dir) == []
    assert list(record_dir.iterdir()) == []


def test_the_checked_write_gives_the_next_run(record_dir: Path) -> None:
    assert _write(record_dir, current_versions()) == 1
    assert _write(record_dir, current_versions()) == 2
    assert [r for r, _p in analysis_files(record_dir)] == [1, 2]
    assert json.loads((record_dir / "analysis_2.json").read_text(encoding="utf-8"))["run"] == 2


# ---------------------------------------------------------------- the best shot data (section 12.2)


def test_the_best_result_is_the_highest_analysis_version_then_the_highest_run(
    record_dir: Path,
) -> None:
    assert best_result(record_dir) == BestResult(None)
    _write(record_dir, MINE)
    _write(record_dir, _with(analysis_version="0.10.0"))  # run 2: a newer analysis
    _write(record_dir, _with(analysis_version="0.9.9"))  # run 3: older than run 2
    assert best_result(record_dir).file.run == 2
    _write(record_dir, _with(analysis_version="0.10.0", settings_version="0.0.1"))  # run 4
    # The same analysis_version: the higher run counts, the settings_version does not.
    best = best_result(record_dir)
    assert best.file.run == 4
    assert best.unreadable == best.later_format == best.no_version == ()


def test_a_file_that_does_not_count_for_the_best_result_is_listed(record_dir: Path) -> None:
    _write(record_dir, MINE)  # run 1: the only file that counts
    _write(record_dir, _with(analysis_version="99.0.0-dev"))  # run 2: not a version number
    _write(record_dir, _with(analysis_version="", settings_version="", detector_version=""))
    (record_dir / "analysis_4.json").write_text("{not json", encoding="utf-8")
    later = _obj(5, _with(analysis_version="99.0.0"))
    later["format_version"] = 2
    (record_dir / "analysis_5.json").write_text(json.dumps(later), encoding="utf-8")
    best = best_result(record_dir)
    assert best.file is not None and best.file.run == 1
    assert [f.run for f in best.no_version] == [2, 3]
    assert [f.run for f in best.unreadable] == [4]
    assert [f.run for f in best.later_format] == [5]


def test_only_files_without_a_version_number_give_no_best_result(record_dir: Path) -> None:
    _write(record_dir, _with(analysis_version="dev"))
    best = best_result(record_dir)
    assert best.file is None and [f.run for f in best.no_version] == [1]


def test_the_best_result_and_decide_can_name_different_files(record_dir: Path) -> None:
    """The best result counts only analysis_version and run (section 12.2); decide compares
    also the settings_version and the detector_version. With the same analysis_version and an
    older settings_version in the higher run, the two name different files."""
    _write(record_dir, _with(settings_version="0.9.0"))  # run 1
    _write(record_dir, _with(settings_version="0.1.0"))  # run 2
    assert best_result(record_dir).file.run == 2
    d = decide(record_dir, _with(settings_version="0.5.0"))
    assert d.action == OLDER and d.file.run == 1


def test_the_candidates_are_in_the_sequence_of_the_rule(record_dir: Path) -> None:
    for version in ("0.5.0", "0.10.0", "0.9.0", "0.10.0"):  # runs 1 to 4
        _write(record_dir, _with(analysis_version=version))
    best = best_result(record_dir)
    assert [f.run for f in best.candidates] == [4, 2, 3, 1]
    assert best.file is best.candidates[0] and best.unusable == ()


def test_a_file_that_the_caller_cannot_use_gives_the_next_file(record_dir: Path) -> None:
    """Issue #355: the fallback of section 12.2. The check gets each file until one is good."""
    for version in ("0.5.0", "0.7.0", "0.6.0"):  # runs 1 to 3
        _write(record_dir, _with(analysis_version=version))
    seen: list[int] = []

    def check(file: ResultFile) -> None:
        seen.append(file.run)
        if file.run != 1:
            raise OverflowError(f"run {file.run}")

    best = best_result(record_dir, check)
    assert best.file is not None and best.file.run == 1 and best.file.error is None
    assert seen == [2, 3, 1]
    assert [(f.run, type(f.error), f.problem) for f in best.unusable] == [
        (2, OverflowError, "run 2"),
        (3, OverflowError, "run 3"),
    ]

    def refuse(file: ResultFile) -> None:
        raise ValueError("no")

    none = best_result(record_dir, refuse)
    assert none.file is None and [f.run for f in none.unusable] == [2, 3, 1]


def test_each_file_that_cannot_be_read_has_its_error(record_dir: Path) -> None:
    _write(record_dir, MINE)
    (record_dir / "analysis_2.json").write_text("{not json", encoding="utf-8")
    (record_dir / "analysis_3.json").write_text("[" * 200_000, encoding="utf-8")
    # A whole number that a 64-bit float cannot hold is not an error of the read: the check of
    # each reader finds it (section 12.2).
    large = _obj(4, MINE) | {"record": 10**400}
    (record_dir / "analysis_4.json").write_text(json.dumps(large), encoding="utf-8")
    later = _obj(5, MINE) | {"format_version": 2}
    (record_dir / "analysis_5.json").write_text(json.dumps(later), encoding="utf-8")
    best = best_result(record_dir)
    assert best.file is not None and best.file.run == 4
    assert best.file.data is not None and best.file.data["record"] == 10**400
    assert [type(f.error) for f in best.unreadable] == [json.JSONDecodeError, RecursionError]
    (file,) = best.later_format
    assert isinstance(file.error, LaterFormatError) and file.later_format
    with pytest.raises(LaterFormatError):
        read_analysis_file(record_dir / "analysis_5.json")
    # The rule for a newer analysis: the damaged files do not stop it.
    decision = decide(record_dir, MINE)
    assert decision.action == LATER_FORMAT and [f.run for f in decision.unreadable] == [2, 3]


def test_each_file_is_read_one_time(record_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for _ in range(3):
        _write(record_dir, MINE)
    reads: list[str] = []
    real = results_mod.read_analysis_file

    def read(path: Path) -> dict[str, Any]:
        reads.append(path.name)
        return real(path)

    monkeypatch.setattr(results_mod, "read_analysis_file", read)
    given = ["analysis_3.json", "analysis.json", "analysis_9.json"]
    best = best_result(record_dir, file_names=given)  # run 2 not listed; run 9 is gone
    assert reads == ["analysis.json", "analysis_3.json", "analysis_9.json"]
    assert [f.run for f in best.candidates] == [3, 1] and best.unreadable == ()
