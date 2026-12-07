"""Session folder, name rules, session.json, record numbers, open and end."""

from __future__ import annotations

import json
import threading
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest
from test_storage_factory import missed_record, shot_record

from flopshot.link.clock import AppClock
from flopshot.link.linklog import read_link_log
from flopshot.storage import labels as lb
from flopshot.storage import names
from flopshot.storage.model import CameraDevice, SessionCounts, SessionNotes
from flopshot.storage.reader import read_events, read_session_info
from flopshot.storage.session import Session, default_data_root, last_record_number
from flopshot.storage.writer import StorageWriter

START = datetime(2026, 12, 20, 19, 30, 5, 123456, tzinfo=UTC)
NOW = "2026-12-20T19:32:05.123456Z"


def make(tmp_path: Path, name: str = "Driver tests", **kw) -> Session:
    kw.setdefault("computer", "CAPTURE-PC")
    kw.setdefault("start", START)
    return Session.create(tmp_path, name, now=lambda: NOW, **kw)


# ------------------------------------------------------------ name rules


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Driver tests", "driver-tests"),
        ("  7i / LED lights!! ", "7i-led-lights"),
        ("Café Übung", "cafe-ubung"),
        ("a__b--c", "a-b-c"),
        ("***", "session"),
        ("", "session"),
        ("x" * 50, "x" * 40),
        ("a" * 39 + " b", "a" * 39),  # no hyphen at the end after the cut
    ],
)
def test_sanitise_name(name: str, expected: str) -> None:
    assert names.sanitise_name(name) == expected


def test_session_folder_name() -> None:
    local = datetime(2026, 12, 20, 14, 30, 5)
    assert names.session_folder_name(local, "Driver tests") == "2026-12-20_143005_driver-tests"
    long = names.session_folder_name(local, "y" * 60, suffix=12)
    assert long == "2026-12-20_143005_" + "y" * 37 + "-12"
    assert len(long.split("_", 2)[2]) == 40


def test_record_names() -> None:
    assert names.record_folder_name(1, "shot") == "0001_shot"
    assert names.record_folder_name(42, "missed", partial=True) == "0042_missed.partial"
    assert names.record_folder_name(10000, "shot") == "10000_shot"
    assert names.parse_record_folder("0003_missed").number == 3
    assert names.parse_record_folder("0004_shot.partial").partial
    for bad in ("1_shot", "0001_other", "0001_shot.tmp", ".gitkeep"):
        assert names.parse_record_folder(bad) is None
    with pytest.raises(ValueError):
        names.record_folder_name(0, "shot")
    with pytest.raises(ValueError):
        names.record_folder_name(1, "orphan")


# ------------------------------------------------------------ create


def test_create_session(tmp_path: Path) -> None:
    s = make(
        tmp_path,
        players=["Justin", "Pete"],
        notes=SessionNotes("Garage bay", "LED", "0.6 m", "first test", ball="normal"),
        controller={"t": "hello", "fw": "0.4.0", "proto": 2, "boot": 77},
        cameras={"a": CameraDevice("cam", "USB#a", None), "b": CameraDevice("cam", "USB#b", "S")},
        camera_settings={"a": {"exposure": -8}, "b": {"exposure": -8}},
    )
    local = START.astimezone()
    assert s.folder.name == local.strftime("%Y-%m-%d_%H%M%S") + "_driver-tests"
    assert (s.folder / "records").is_dir() and (s.folder / "orphans").is_dir()
    data = json.loads((s.folder / "session.json").read_text(encoding="utf-8"))
    assert list(data) == [
        "format",
        "format_version",
        "session_id",
        "name",
        "start_utc",
        "end_utc",
        "computer",
        "app",
        "controller",
        "cameras",
        "players",
        "notes",
        "counts",
    ]
    assert data["format"] == "flopshot-session" and data["format_version"] == 1
    assert data["name"] == "Driver tests"  # the name as the user typed it
    assert data["start_utc"] == "2026-12-20T19:30:05.123456Z" and data["end_utc"] is None
    assert data["computer"] == "CAPTURE-PC"
    assert data["controller"]["fw"] == "0.4.0"
    assert data["cameras"]["b"] == {
        "name": "cam",
        "path": "USB#b",
        "serial": "S",
        "settings": {"exposure": -8},
    }
    assert data["players"] == ["Justin", "Pete"]
    assert data["notes"]["ball"] == "normal"
    assert len(data["session_id"]) == 36
    events, _ = read_events(s.events_path)
    assert events == [{"utc": "2026-12-20T19:30:05.123456Z", "type": "session_start"}]
    assert s.link_log_path == s.folder / "link.log"
    assert not list(s.folder.glob("*.tmp"))
    s.close()


def test_start_time_must_have_a_zone(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        make(tmp_path, start=datetime(2026, 1, 1))


def test_folder_collision_gives_a_new_name(tmp_path: Path) -> None:
    a = make(tmp_path)
    b = make(tmp_path)
    c = make(tmp_path)
    assert b.folder.name == a.folder.name + "-2"
    assert c.folder.name == a.folder.name + "-3"
    assert len({a.session_id, b.session_id, c.session_id}) == 3
    for s in (a, b, c):
        s.close()


def test_folder_name_uses_local_time(tmp_path: Path) -> None:
    start = datetime(2026, 12, 20, 23, 59, 59, tzinfo=timezone(timedelta(hours=-5)))
    s = make(tmp_path, "x", start=start)
    assert s.folder.name.startswith(start.astimezone().strftime("%Y-%m-%d_%H%M%S"))
    assert s.info.start_utc == "2026-12-21T04:59:59.000000Z"
    s.close()


def test_default_data_root() -> None:
    assert default_data_root() == Path.home() / "FlopShot" / "data"


# ------------------------------------------------------------ numbers


def test_record_numbers_reserve_partial_folders(tmp_path: Path) -> None:
    s = make(tmp_path)
    assert s.allocate_record("shot") == 1
    assert s.allocate_record("missed") == 2
    assert s.allocate_record("shot") == 3
    assert sorted(p.name for p in s.records_dir.iterdir()) == [
        "0001_shot.partial",
        "0002_missed.partial",
        "0003_shot.partial",
    ]
    assert s.last_record_number == 3
    with pytest.raises(ValueError):
        s.allocate_record("orphan")
    s.close()


def test_numbers_are_unique_across_threads(tmp_path: Path) -> None:
    s = make(tmp_path)
    got: list[int] = []
    lock = threading.Lock()

    def take() -> None:
        for _ in range(20):
            n = s.allocate_record("shot")
            with lock:
                got.append(n)

    threads = [threading.Thread(target=take) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(got) == list(range(1, 81))
    s.close()


def test_open_continues_after_the_highest_number(tmp_path: Path) -> None:
    s = make(tmp_path)
    for _ in range(3):
        s.allocate_record("shot")
    w = StorageWriter(s.folder, s.events).start()
    w.submit(shot_record(1))
    assert w.close(10)
    s.close()  # the app stops without an end
    # a folder that is not a record is ignored
    (s.records_dir / "notes").mkdir()
    assert last_record_number(s.folder) == 3

    again = Session.open(s.folder, now=lambda: NOW)
    assert again.session_id == s.session_id
    assert again.allocate_record("shot") == 4
    events, _ = read_events(again.events_path)
    assert events[-1] == {"utc": NOW, "type": "session_start", "resume": True}
    again.close()


def test_open_an_ended_session_makes_it_open_again(tmp_path: Path) -> None:
    s = make(tmp_path)
    s.end(SessionCounts())
    assert read_session_info(s.folder).end_utc == NOW
    again = Session.open(s.folder)
    assert read_session_info(s.folder).end_utc is None
    again.close()


# ------------------------------------------------------------ changes and end


def test_update_rewrites_session_json_atomically(tmp_path: Path) -> None:
    s = make(tmp_path, players=["Justin"])
    s.set_players(["Justin", "Pete"])
    s.set_notes(SessionNotes(location="Range", ball="radar"))
    s.set_controller({"t": "hello", "fw": "0.4.1", "proto": 2})
    s.set_cameras({"a": CameraDevice("n", "p", None), "b": None}, {"a": {"gain": 3}})
    info = read_session_info(s.folder)
    assert info.players == ["Justin", "Pete"]
    assert info.notes.location == "Range" and info.notes.ball == "radar"
    assert info.controller == {"t": "hello", "fw": "0.4.1", "proto": 2}
    assert info.camera_settings["a"] == {"gain": 3}
    assert info.cameras["b"] is None
    assert not list(s.folder.glob("*.tmp"))
    with pytest.raises(ValueError):
        s.update(session_id="x")
    s.close()


def test_failed_rewrite_keeps_the_old_file(tmp_path: Path) -> None:
    s = make(tmp_path, players=["Justin"])
    before = (s.folder / "session.json").read_bytes()
    with pytest.raises(ValueError):
        s.update(players=[float("nan")])  # not valid JSON: refused before the replace
    assert (s.folder / "session.json").read_bytes() == before
    assert s.info.players == ["Justin"]
    assert not list(s.folder.glob("*.tmp"))
    s.close()


def test_end_counts_the_records(tmp_path: Path) -> None:
    s = make(tmp_path)
    fail = shot_record(s.allocate_record("shot"))
    fail.checks = {"version": 1, "verdict": "fail", "results": []}
    passed = shot_record(s.allocate_record("shot"))
    passed.labels = lb.toggle_report(passed.labels, "false_trigger", "key", NOW)
    missed = missed_record(s.allocate_record("missed"))
    missed.labels = lb.toggle_report(missed.labels, "bad_capture", "key", NOW)
    s.allocate_record("shot")  # stays .partial: not counted
    w = StorageWriter(s.folder, s.events).start()
    for r in (fail, passed, missed):
        w.submit(r)
    assert w.close(10)
    s.events.controller("restart", 2, {"t": "hello", "boot": 5})
    info = s.end()
    assert info.end_utc == NOW
    assert info.counts == SessionCounts(
        shots=2, missed=1, passed=1, failed=1, false_trigger=1, bad_capture=1, restarts=1
    )
    data = json.loads((s.folder / "session.json").read_text(encoding="utf-8"))
    assert data["counts"] == {
        "shots": 2,
        "missed": 1,
        "pass": 1,
        "fail": 1,
        "false_trigger": 1,
        "bad_capture": 1,
        "restarts": 1,
    }
    events, _ = read_events(s.events_path)
    assert events[-1] == {"utc": NOW, "type": "session_end"}
    with pytest.raises(RuntimeError):
        s.allocate_record("shot")
    with pytest.raises(RuntimeError):
        s.set_players([])


def test_link_log_uses_the_link_package_writer(tmp_path: Path) -> None:
    s = make(tmp_path)
    clock = AppClock(perf_ns=0, utc_ns=1_797_795_005_123_456_000)
    log = s.open_link_log(clock)
    log.write(0, "<", '@{"t":"hello"}')
    log.close()
    rows = list(read_link_log(s.link_log_path))
    assert [(r.utc, r.direction, r.line) for r in rows] == [
        ("2026-12-20T19:30:05.123456Z", "<", '@{"t":"hello"}')
    ]
    s.close()
