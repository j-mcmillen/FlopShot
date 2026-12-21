"""One rule for the best analysis result (issue #355; shot record format, sections 12.2 and
12.10): the index, the comparison report and the send to OpenGolfSim take the same file.

The rule: the highest ``analysis_version`` (as version numbers), then the highest ``run``. If
that file cannot be used, the next file of this sequence counts. The send tests are dry runs:
they open no connection."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from dataset_rig import add_analysis, add_shot, make_session, value_object

from flopshot.dataset import comparison
from flopshot.dataset.analysis_index import read_record_analysis
from flopshot.dataset.index import DataIndex
from flopshot.output import session_send
from flopshot.storage.reader import read_session

RULES = session_send.SendRules(
    allow_estimated=True, missing_hla_as_zero=True, spin_if_none_rpm=3000.0
)


def _version(one: Path) -> None:
    add_analysis(one, 3, analysis_version="0.4.9")


def _run(one: Path) -> None:
    add_analysis(one, 3, analysis_version="0.5.0")


def _damaged(one: Path) -> None:
    (one / "analysis_3.json").write_text("{not json", encoding="utf-8")


def _deep(one: Path) -> None:
    (one / "analysis_3.json").write_text("[" * 200_000, encoding="utf-8")


def _other_format(one: Path) -> None:
    (one / "analysis_3.json").write_text('{"format": "other"}', encoding="utf-8")


def _later_format(one: Path) -> None:
    add_analysis(one, 3, analysis_version="9.0.0", format_version=99)


def _no_version(one: Path) -> None:
    add_analysis(one, 3, analysis_version="9.0.0-dev")


def _large_number(one: Path) -> None:
    """Section 12.10: "a number that is too large" for the program."""
    shot = {"vla_deg": value_object(111.5)}
    path = add_analysis(one, 3, analysis_version="9.0.0", shot=shot)
    text = path.read_text(encoding="utf-8")
    assert text.count("111.5") == 1
    path.write_text(text.replace("111.5", "9" * 400), encoding="utf-8")


CASES: dict[Callable[[Path], None], tuple[str, str | None]] = {
    # The change of a record with runs 1 (0.4.0) and 2 (0.5.0): the best file, and the reason
    # in the notes for a file that does not count.
    _version: ("analysis_2.json", None),
    _run: ("analysis_3.json", None),
    _damaged: ("analysis_2.json", "cannot be read"),
    _deep: ("analysis_2.json", "cannot be read"),
    _other_format: ("analysis_2.json", "cannot be read"),
    _later_format: ("analysis_2.json", "format"),
    _no_version: ("analysis_2.json", "is not a version number"),
    _large_number: ("analysis_2.json", "cannot be read"),
}


@pytest.mark.parametrize("case", CASES, ids=lambda f: f.__name__.strip("_"))
def test_the_index_the_comparison_and_the_send_take_the_same_result(
    tmp_path: Path, case: Callable[[Path], None]
) -> None:
    expected, reason = CASES[case]
    session = make_session(tmp_path)
    one = add_shot(session, 1, payload=True)
    add_analysis(one, 1, analysis_version="0.4.0")
    add_analysis(one, 2, analysis_version="0.5.0")
    case(one)

    (summary,) = DataIndex(tmp_path).records([session])
    rows = comparison.session_rows(read_session(session), mic_distance_m=1.0).rows
    (line,) = session_send.run_send(session, rules=RULES, dry_run=True).lines
    assert (summary.shot_data.file, rows[0].analysis_file, line.file) == (expected,) * 3
    assert line.outcome == session_send.SENT
    index_notes = "; ".join(summary.analysis.notes)
    for notes in (index_notes, rows[0].note, line.text):
        assert reason is None or ("analysis_3.json" in notes and reason in notes)
    assert str(tmp_path) not in index_notes + rows[0].note


def test_no_file_that_counts_gives_no_result_in_the_three_places(tmp_path: Path) -> None:
    session = make_session(tmp_path)
    one = add_shot(session, 1, payload=True)
    _damaged(one)
    add_analysis(one, 1, analysis_version="")
    assert not read_record_analysis(one).has_result
    rows = comparison.session_rows(read_session(session), mic_distance_m=1.0).rows
    assert not rows[0].has_result and comparison.NOTE_NO_RESULT in rows[0].note
    (line,) = session_send.run_send(session, rules=RULES, dry_run=True).lines
    assert line.outcome == session_send.NOT_SENT and "no analysis result" in line.text


def test_the_comparison_adds_the_check_of_the_format_and_takes_the_next_file(
    tmp_path: Path,
) -> None:
    """Section 12.10: only the report does the full check of the fields. The best file does not
    agree with the format: the report takes the next file and tells it."""
    session = make_session(tmp_path)
    one = add_shot(session, 1, payload=True)
    add_analysis(one, 1, analysis_version="0.4.0")
    path = add_analysis(one, 2, analysis_version="0.5.0")
    data = json.loads(path.read_text(encoding="utf-8"))
    data["origin"] = "other"
    path.write_text(json.dumps(data), encoding="utf-8")
    rows = comparison.session_rows(read_session(session), mic_distance_m=1.0).rows
    assert rows[0].analysis_file == "analysis.json"
    assert "analysis_2.json does not agree with the format: " in rows[0].note
    assert comparison.NOTE_NO_RESULT not in rows[0].note
    assert read_record_analysis(one).shot_data.file == "analysis_2.json"


def test_a_refused_best_result_never_sends_an_older_result(tmp_path: Path) -> None:
    """A refusal of the rule of the values (here: a failed result) is not a file that cannot be
    used: the best result stays the best result, and the send does not take the next file."""
    session = make_session(tmp_path)
    one = add_shot(session, 1, payload=True)
    add_analysis(one, 1, analysis_version="0.4.0")
    add_analysis(one, 2, analysis_version="0.5.0", result="failed")
    (line,) = session_send.run_send(session, rules=RULES, dry_run=True).lines
    assert line.outcome == session_send.NOT_SENT
    assert "analysis_2.json" in line.text and "the result is failed" in line.text


def test_the_send_takes_the_next_file_after_an_error_of_the_rule_of_the_values(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = make_session(tmp_path)
    one = add_shot(session, 1, payload=True)
    add_analysis(one, 1, analysis_version="0.4.0")
    add_analysis(one, 2, analysis_version="0.5.0")
    real = session_send.decide_shot

    def decide(data: Any, *args: Any, **kwargs: Any) -> Any:
        if data["run"] == 2:
            raise OverflowError("int too large to convert to float")
        return real(data, *args, **kwargs)

    monkeypatch.setattr(session_send, "decide_shot", decide)
    (line,) = session_send.run_send(session, rules=RULES, dry_run=True).lines
    assert (line.outcome, line.file) == (session_send.SENT, "analysis.json")
    assert "analysis_2.json cannot be read (int too large to convert to float)" in line.text
