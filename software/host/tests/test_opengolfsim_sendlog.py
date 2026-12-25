"""The event ``opengolfsim_send`` of events.jsonl and its reader (issue #425; shot record
format, section 6.2): ``EventLog.opengolfsim_send`` and ``flopshot.output.sendlog``."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from flopshot.output.opengolfsim import OpenGolfSimShot
from flopshot.output.sendlog import read_send_events, send_events, sent_records
from flopshot.output.sendstate import SEND_EVENT_TYPE, SendEvent
from flopshot.storage import events as storage_events
from flopshot.storage.events import EventLog
from flopshot.storage.reader import compute_counts, read_events

T = "2026-12-20T19:30:05.123456Z"
LATER = "2026-12-20T19:31:00.000000Z"
SHOT = OpenGolfSimShot(150.0, 12.5, -1.5, 2700.0, 3.25)


def _event(record: int | None = 1, outcome: str = "sent", **changes: Any) -> dict[str, Any]:
    """A send event as the reader of events.jsonl gives it."""
    fields = SendEvent(record, outcome, outcome).fields()
    return {"utc": T, "type": SEND_EVENT_TYPE, **fields, **changes}


def test_the_type_of_the_storage_and_of_the_output_are_the_same_text() -> None:
    assert storage_events.OPENGOLFSIM_SEND == SEND_EVENT_TYPE
    assert SEND_EVENT_TYPE in storage_events.EVENT_TYPES


def test_a_send_event_comes_back_from_the_file_with_each_field(tmp_path: Path) -> None:
    sent = SendEvent(
        record=3,
        outcome="sent",
        kind="sent",
        attempt=2,
        answer="shot echoed",
        notes=("the spin rate is estimated",),
        values=SHOT,
        file="analysis.json",
        host="127.0.0.1",
        port=4000,
        played=True,
    )
    refused = SendEvent(record=4, outcome="not_sent", kind="refused_by_rule", reason="no spin")
    test_shot = SendEvent(record=None, outcome="sent", kind="sent", values=SHOT)
    path = tmp_path / "events.jsonl"
    with EventLog(path, now=lambda: T) as log:
        for event in (sent, refused, test_shot):
            written = log.opengolfsim_send(event.fields(), utc=LATER)
            assert written == {"utc": LATER, "type": SEND_EVENT_TYPE, **event.fields()}
        log.opengolfsim_send(sent.fields())
    first, second, third, fourth = read_send_events(tmp_path)
    assert first == {
        "utc": LATER,
        "type": "opengolfsim_send",
        "record": 3,
        "outcome": "sent",
        "kind": "sent",
        "attempt": 2,
        "again": True,
        "reason": "",
        "answer": "shot echoed",
        "notes": ["the spin rate is estimated"],
        "values": {
            "ballSpeed": 150.0,
            "verticalLaunchAngle": 12.5,
            "horizontalLaunchAngle": -1.5,
            "spinSpeed": 2700.0,
            "spinAxis": 3.25,
        },
        "unit": "imperial",
        "file": "analysis.json",
        "origin": "live",
        "host": "127.0.0.1",
        "port": 4000,
        "played": True,
    }
    assert second["values"] is None and second["file"] is None and second["again"] is False
    assert third["record"] is None
    assert fourth["utc"] == T  # without utc: the time source of the log


def test_a_float_that_is_not_finite_is_written_as_null(tmp_path: Path) -> None:
    fields = _event()
    del fields["utc"], fields["type"]
    fields["values"] = {"ballSpeed": float("nan"), "spinSpeed": float("inf"), "spinAxis": 0.0}
    with EventLog(tmp_path / "events.jsonl", now=lambda: T) as log:
        log.opengolfsim_send(fields)
    (event,) = read_send_events(tmp_path)
    assert event["values"] == {"ballSpeed": None, "spinSpeed": None, "spinAxis": 0.0}


def test_send_events_keeps_the_order_and_skips_the_events_that_are_not_complete() -> None:
    good = [_event(2), _event(None), _event(1, "not_sent"), _event(1, "a new outcome")]
    without_kind = _event(5)
    del without_kind["kind"]
    without_record = _event(5)
    del without_record["record"]
    bad = [
        {"utc": T, "type": "record", "record": 5, "kind": "shot", "outcome": "sent"},
        without_kind,
        without_record,
        *({**_event(5), "record": value} for value in ("5", 5.0, True, 0, [5])),
        *({**_event(5), "outcome": value} for value in ("", None, ["sent"])),
        _event(5, utc=None),
    ]
    events = [good[0], *bad, *good[1:]]
    assert send_events(events) == good
    assert set(sent_records(events)) == {2}


def test_sent_records_gives_the_last_sent_event_of_each_record() -> None:
    events = [
        _event(1, utc="t1"),
        _event(2, "not_sent", utc="t2"),
        _event(None, utc="t3"),
        _event(1, utc="t4", attempt=2),
        _event(1, "not_sent", utc="t5", attempt=3),  # OpenGolfSim still has the shot
    ]
    assert {n: e["utc"] for n, e in sent_records(events).items()} == {1: "t4"}


def test_a_session_without_send_events_or_with_a_damaged_line(tmp_path: Path) -> None:
    assert read_send_events(tmp_path) == []  # no events.jsonl
    path = tmp_path / "events.jsonl"
    old = {"utc": T, "type": "session_start"}
    path.write_text(json.dumps(old) + "\n", encoding="utf-8")
    assert read_send_events(tmp_path) == []
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(_event(7)) + "\n" + json.dumps(_event(8))[:40])
    assert [e["record"] for e in read_send_events(tmp_path)] == [7]


def test_the_general_reader_reads_a_session_with_send_events(tmp_path: Path) -> None:
    with EventLog(tmp_path / "events.jsonl", now=lambda: T) as log:
        log.controller("restart", 2, None)
        log.opengolfsim_send(SendEvent(1, "sent", "sent", values=SHOT).fields())
    events, bad = read_events(tmp_path / "events.jsonl")
    assert [e["type"] for e in events] == ["controller", "opengolfsim_send"] and bad == 0
    assert compute_counts(tmp_path).restarts == 1


def test_a_field_with_the_name_of_a_field_of_the_log_is_refused(tmp_path: Path) -> None:
    with (
        EventLog(tmp_path / "events.jsonl", now=lambda: T) as log,
        pytest.raises((TypeError, ValueError)),
    ):
        log.opengolfsim_send({"record": 1, "type": "error"})
