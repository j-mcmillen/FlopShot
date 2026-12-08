"""events.jsonl: one object on each line, utc + type + fields, flushed, thread-safe."""

from __future__ import annotations

import json
import threading
from pathlib import Path

import numpy as np
import pytest
from conftest import EXAMPLE

from flopshot.link.clock import parse_utc
from flopshot.storage.events import EventLog, utc_now
from flopshot.storage.reader import read_events

T = "2026-12-20T19:30:05.123456Z"


def test_format_of_each_type(tmp_path: Path) -> None:
    path = tmp_path / "events.jsonl"
    hello = {
        "t": "hello",
        "fw": "0.4.0",
        "proto": 2,
        "now_us": 11152000,
        "boot": 3660599584,
        "ring_s": 16,
    }
    with EventLog(path, now=lambda: T) as ev:
        ev.session_start()
        ev.controller("connect", 1, hello)
        ev.state({"t": "state", "state": "ready", "mode": "normal", "seconds": 300})
        ev.settings("camera_a", "gain", 4, 6)
        ev.fault({"t": "fault", "text": "bank"})
        ev.record(1, "shot", "pass")
        ev.report(1, "false_trigger")
        ev.orphan_frame("b", "2026-12-20T19-30-05-123456Z_b.png")
        ev.error("storage", "disk full")
        ev.session_end("2026-12-20T19:32:05.123456Z")
    lines = path.read_text(encoding="utf-8").split("\n")
    assert lines[-1] == ""
    objs = [json.loads(line) for line in lines[:-1]]
    assert all(list(o)[:2] == ["utc", "type"] for o in objs)
    assert [o["type"] for o in objs] == [
        "session_start",
        "controller",
        "state",
        "settings",
        "fault",
        "record",
        "report",
        "orphan_frame",
        "error",
        "session_end",
    ]
    assert objs[3] == {
        "utc": T,
        "type": "settings",
        "target": "camera_a",
        "name": "gain",
        "old": 4,
        "new": 6,
    }
    assert objs[5] == {"utc": T, "type": "record", "record": 1, "kind": "shot", "verdict": "pass"}
    assert objs[-1]["utc"] == "2026-12-20T19:32:05.123456Z"
    # the same text as the lines of the example session
    example = (EXAMPLE / "events.jsonl").read_text(encoding="utf-8").split("\n")
    assert lines[0] == example[0]
    assert lines[1] == example[1]


def test_each_line_is_flushed(tmp_path: Path) -> None:
    path = tmp_path / "events.jsonl"
    ev = EventLog(path, now=lambda: T)
    ev.error("core", "first")
    # another reader sees the line while the log is still open
    assert read_events(path)[0] == [{"utc": T, "type": "error", "source": "core", "text": "first"}]
    ev.close()
    with pytest.raises(ValueError):
        ev.error("core", "after the close")


def test_bad_arguments(tmp_path: Path) -> None:
    with EventLog(tmp_path / "e.jsonl") as ev:
        with pytest.raises(ValueError):
            ev.append("shot_done")
        with pytest.raises(ValueError):
            ev.append("error", utc=T, type="x")
        with pytest.raises(ValueError):
            ev.settings("camera_c", "gain", 1, 2)
        with pytest.raises(ValueError):
            ev.controller("boot", 1, None)


def test_numpy_values_and_default_time(tmp_path: Path) -> None:
    with EventLog(tmp_path / "e.jsonl") as ev:
        obj = ev.settings("controller", "radar_threshold", np.float32(6.0), np.int64(7))
    parse_utc(obj["utc"])
    assert parse_utc(utc_now()) >= parse_utc(obj["utc"])
    (row,), bad = read_events(tmp_path / "e.jsonl")
    assert row["old"] == 6.0 and row["new"] == 7 and bad == 0


def test_thread_safe_lines(tmp_path: Path) -> None:
    path = tmp_path / "events.jsonl"
    ev = EventLog(path, now=lambda: T)
    text = "x" * 2000

    def work(k: int) -> None:
        for i in range(200):
            ev.error(f"t{k}", f"{i} {text}")

    threads = [threading.Thread(target=work, args=(k,)) for k in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    ev.close()
    events, bad = read_events(path)
    assert bad == 0 and len(events) == 1200


def test_reader_skips_a_damaged_last_line(tmp_path: Path) -> None:
    path = tmp_path / "events.jsonl"
    path.write_text(
        f'{{"utc": "{T}", "type": "session_start"}}\n["not an event"]\n{{"utc": "{T}", "ty',
        encoding="utf-8",
        newline="\n",
    )
    events, bad = read_events(path)
    assert events == [{"utc": T, "type": "session_start"}] and bad == 2
    assert read_events(tmp_path / "none.jsonl") == ([], 0)


def test_not_finite_floats_are_written_as_null(tmp_path: Path) -> None:
    path = tmp_path / "events.jsonl"
    with EventLog(path, now=lambda: T) as ev:
        ev.fault({"t": "fault", "v": float("nan"), "w": [np.float32("inf"), 1.5]})
    (event,), bad = read_events(path)
    assert bad == 0 and event["record"] == {"t": "fault", "v": None, "w": [None, 1.5]}


def test_a_torn_last_line_gets_a_line_end_first(tmp_path: Path) -> None:
    """D3: a new event is never joined to a damaged last line."""
    path = tmp_path / "events.jsonl"
    path.write_bytes(b'{"utc": "x", "type": "session_start"}\n{"utc": "y", "ty\x00\x00')
    with EventLog(path, now=lambda: T) as ev:
        ev.session_start(resume=True)
    events, bad = read_events(path)
    assert bad == 1
    assert events[-1] == {"utc": T, "type": "session_start", "resume": True}
    empty = tmp_path / "empty.jsonl"
    empty.write_bytes(b"")
    with EventLog(empty, now=lambda: T) as ev:
        ev.session_end()
    assert empty.read_bytes().startswith(b'{"utc"')
