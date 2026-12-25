"""The command ``flopshot-opengolfsim-send`` skips the shots that the app sent before (issue
#425; docs/opengolfsim-output.md, section 8). The app writes the event ``opengolfsim_send`` for
each send; ``--again`` sends these shots again.

The tests open no connection: the shots go to a fake output object, or the run is a dry run."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import pytest
from dataset_rig import add_analysis, add_missed, add_shot, make_session, value_object

from flopshot.output import session_send
from flopshot.output.opengolfsim import OpenGolfSimShot
from flopshot.output.sendstate import SendEvent
from flopshot.storage.events import EventLog

SENT_UTC = "2026-12-20T19:32:00.000000Z"
RULES = session_send.SendRules(allow_estimated=True, missing_hla_as_zero=True)
OPTIONS = ("--allow-estimated", "--missing-hla-as-zero")
SKIPPED = f"skipped: sent to OpenGolfSim on {SENT_UTC} (use --again to send it again)"


class FakeOutput:
    """An output that takes each shot and opens no connection."""

    def __init__(self) -> None:
        self.shots: list[OpenGolfSimShot] = []

    def __call__(self, host: str, port: int, *, timeout_s: float) -> FakeOutput:
        return self

    def send_now(self, shot: OpenGolfSimShot) -> dict[str, object] | None:
        self.shots.append(shot)
        return {"Code": 200}

    def close(self) -> None:
        pass


@pytest.fixture
def session(tmp_path: Path) -> Path:
    """3 shot records with a result, and one missed-shot record (number 4)."""
    folder = make_session(tmp_path)
    for number in (1, 2, 3):
        add_analysis(add_shot(folder, number, payload=True))
    add_missed(folder, 4)
    return folder


def _log(
    folder: Path, record: int | None, outcome: str = "sent", kind: str = "sent", **fields: Any
) -> None:
    """The app writes one send event."""
    with EventLog(folder / "events.jsonl", now=lambda: SENT_UTC) as log:
        log.opengolfsim_send(SendEvent(record, outcome, kind, **fields).fields())


def _send(folder: Path, **options: Any) -> tuple[session_send.SendSummary, FakeOutput]:
    output = FakeOutput()
    summary = session_send.run_send(
        folder,
        rules=RULES,
        gap_s=0.0,
        output_factory=output,  # type: ignore[arg-type]
        **options,
    )
    return summary, output


def _outcomes(summary: session_send.SendSummary) -> dict[int, str]:
    return {line.number: line.outcome for line in summary.lines}


def test_a_shot_that_the_app_sent_is_skipped_and_the_exit_status_is_0(session: Path) -> None:
    _log(session, 3)
    said: list[str] = []
    summary, output = _send(session, progress=said.append)
    assert _outcomes(summary) == {
        1: session_send.SENT,
        2: session_send.SENT,
        3: session_send.SKIPPED,
        4: session_send.NEVER,
    }
    assert len(output.shots) == 2
    assert f"record 0003: {SKIPPED}" in said
    assert summary.exit_status == session_send.EXIT_OK
    assert "2 sent, 0 not sent, 1 never sent" in summary.text()
    assert (
        "1 skipped: sent to OpenGolfSim before (use --again to send them again)." in summary.text()
    )


def test_again_sends_also_the_shots_that_the_app_sent(session: Path) -> None:
    _log(session, 3)
    summary, output = _send(session, again=True)
    assert len(output.shots) == 3
    assert summary.count(session_send.SKIPPED) == 0
    assert "skipped" not in summary.text()


def test_only_the_outcome_sent_of_the_same_record_skips(session: Path) -> None:
    _log(session, None)  # the test shot
    _log(session, 1, "not_sent", "refused_by_rule")
    _log(session, 2, "not_sent", "failed")
    summary, output = _send(session)
    assert len(output.shots) == 3 and summary.count(session_send.SKIPPED) == 0


def test_a_later_attempt_that_did_not_go_keeps_the_skip(session: Path) -> None:
    _log(session, 1)
    _log(session, 1, "not_sent", "not_sent")
    summary, _ = _send(session)
    assert _outcomes(summary)[1] == session_send.SKIPPED


def test_the_skip_comes_before_the_rule_of_the_values_and_after_the_labels(tmp_path: Path) -> None:
    folder = make_session(tmp_path)
    estimated = {"ball_speed_mps": value_object(50.0, "estimated")}
    add_analysis(add_shot(folder, 1, payload=True), result="partial", shot=estimated)
    add_analysis(add_shot(folder, 2, payload=True, false_trigger=True))
    _log(folder, 1)
    _log(folder, 2)
    summary = session_send.run_send(folder, dry_run=True)  # strict: no estimated value
    assert _outcomes(summary) == {1: session_send.SKIPPED, 2: session_send.NEVER}
    assert summary.exit_status == session_send.EXIT_OK


def test_dry_run_shows_the_skip_and_again_shows_the_shot(
    session: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _log(session, 1)
    args = [str(session), "--dry-run", *OPTIONS]
    assert session_send.main(args) == session_send.EXIT_OK
    out = capsys.readouterr().out
    assert f"record 0001: {SKIPPED}" in out
    assert "2 would be sent" in out and "1 skipped" in out
    assert session_send.main([*args, "--again"]) == session_send.EXIT_OK
    out = capsys.readouterr().out
    assert "record 0001: would send analysis.json" in out and "3 would be sent" in out


def test_the_command_writes_no_file_thus_a_second_run_sends_again(session: Path) -> None:
    """The limit of the command: only the app writes send events."""
    _log(session, 3)

    def files() -> dict[Path, str]:
        return {
            p: hashlib.sha256(p.read_bytes()).hexdigest() for p in session.rglob("*") if p.is_file()
        }

    before = files()
    for _ in range(2):
        _, output = _send(session)
        assert len(output.shots) == 2
    assert files() == before


def test_the_help_tells_the_option_again_and_the_limit() -> None:
    text = " ".join(session_send.build_parser().format_help().split())
    assert "--again also send the shots that the app sent before" in text
    assert "keeps no record of its own sends" in text


def test_the_skip_line_names_the_other_address(session: Path) -> None:
    _log(session, 1, host="192.0.2.7", port=3999)
    _log(session, 2, host="127.0.0.1", port=3999)
    said: list[str] = []
    _send(session, port=3999, progress=said.append)
    assert (
        "record 0001: skipped: sent to OpenGolfSim at 192.0.2.7:3999, not at 127.0.0.1:3999, on "
        f"{SENT_UTC} (use --again to send it again)"
    ) in said
    assert f"record 0002: {SKIPPED}" in said


def test_a_shot_that_is_possibly_there_gets_a_note(session: Path) -> None:
    _log(session, 1, "not_sent", "failed")
    _log(session, 2, "not_sent", "failed")
    _log(session, 2)  # a later attempt went: the skip is sufficient
    _log(session, 3, "not_sent", "not_sent")
    summary, output = _send(session)
    note = (
        f"the app had a fault in the send of this shot on {SENT_UTC}: OpenGolfSim possibly has it"
    )
    assert [note in line.text for line in summary.lines] == [True, False, False, False]
    assert len(output.shots) == 2


@pytest.mark.parametrize("damage", ["a cut line", "a bad field"])
def test_a_damaged_send_event_gives_one_warning(session: Path, damage: str) -> None:
    _log(session, 1)
    _log(session, 2)
    said: list[str] = []
    _send(session, progress=said.append, dry_run=True)
    assert not [t for t in said if "WARNING" in t]
    events = session / "events.jsonl"
    text = events.read_text(encoding="utf-8")
    old, new = (
        ('"record": 1', '"record": "1"')
        if '"record": 1' in text
        else (
            '"record":1',
            '"record":"1"',
        )
    )
    lines = text.splitlines()
    index = next(i for i, line in enumerate(lines) if old in line)
    lines[index] = lines[index][:40] if damage == "a cut line" else lines[index].replace(old, new)
    events.write_text("\n".join(lines) + "\n", encoding="utf-8")
    said.clear()
    summary, _ = _send(session, progress=said.append)
    assert _outcomes(summary)[1] == session_send.SENT
    assert [t for t in said if "WARNING" in t] == [session_send.DAMAGED_EVENTS_TEXT.format(n=1)]
