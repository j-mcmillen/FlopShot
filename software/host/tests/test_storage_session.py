"""Session folder, name rules, session.json, record numbers, open and end."""

from __future__ import annotations

import json
import os
import threading
import time
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest
from test_storage_factory import missed_record, shot_record

from flopshot.link.clock import AppClock
from flopshot.link.linklog import read_link_log
from flopshot.storage import labels as lb
from flopshot.storage import names
from flopshot.storage import results as results_mod
from flopshot.storage import session as session_mod
from flopshot.storage.model import CameraDevice, SessionCounts, SessionNotes
from flopshot.storage.reader import read_events, read_session_info
from flopshot.storage.results import analysis_file_name, write_analysis_file
from flopshot.storage.session import (
    Session,
    SessionInUseError,
    data_root_warning,
    default_data_root,
    last_record_number,
)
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
        players=["Jordan", "Pete"],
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
    assert data["players"] == ["Jordan", "Pete"]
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
    s = make(tmp_path, players=["Jordan"])
    s.set_players(["Jordan", "Pete"])
    s.set_notes(SessionNotes(location="Range", ball="radar"))
    s.set_controller({"t": "hello", "fw": "0.4.1", "proto": 2})
    s.set_cameras({"a": CameraDevice("n", "p", None), "b": None}, {"a": {"gain": 3}})
    info = read_session_info(s.folder)
    assert info.players == ["Jordan", "Pete"]
    assert info.notes.location == "Range" and info.notes.ball == "radar"
    assert info.controller == {"t": "hello", "fw": "0.4.1", "proto": 2}
    assert info.camera_settings["a"] == {"gain": 3}
    assert info.cameras["b"] is None
    assert not list(s.folder.glob("*.tmp"))
    with pytest.raises(ValueError):
        s.update(session_id="x")
    s.close()


def test_failed_rewrite_keeps_the_old_file(tmp_path: Path) -> None:
    s = make(tmp_path, players=["Jordan"])
    before = (s.folder / "session.json").read_bytes()
    with pytest.raises(TypeError):
        s.update(players=[object()])  # not valid JSON: refused before the replace
    assert (s.folder / "session.json").read_bytes() == before
    assert s.info.players == ["Jordan"]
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


# ------------------------------------------------------------ lock and reopen (review fixes)


def test_a_session_in_use_cannot_be_opened_again(tmp_path: Path) -> None:
    """D4 / proof P4: a second Session on the same folder gets SessionInUseError."""
    s = make(tmp_path)
    with pytest.raises(SessionInUseError, match="in use"):
        Session.open(s.folder, now=lambda: NOW)
    assert (s.folder / "session.lock").exists()
    s.close()
    again = Session.open(s.folder, now=lambda: NOW)
    with pytest.raises(SessionInUseError):
        Session.open(s.folder, now=lambda: NOW)
    again.end(SessionCounts())  # the end releases the lock too
    Session.open(s.folder, now=lambda: NOW).close()


def test_allocate_skips_a_number_with_a_folder_of_another_kind(tmp_path: Path) -> None:
    s = make(tmp_path)
    (s.records_dir / "0001_missed").mkdir()  # for example from a second app before the lock
    (s.records_dir / "0002_shot.partial").mkdir()
    s._last_number = 0  # as if the folders came after the start
    assert s.allocate_record("shot") == 3
    s.close()


def test_open_after_a_torn_last_event_line_keeps_the_resume_event(tmp_path: Path) -> None:
    """D3 / proof P2: the stop of the app in the middle of a line."""
    s = make(tmp_path)
    s.events.append("state", record={"t": "state"})
    s.close()
    with s.events_path.open("ab") as f:
        f.write(b'{"utc": "2026-12-20T19:31:00.000000Z", "type": "st')
    again = Session.open(s.folder, now=lambda: NOW)
    again.close()
    events, bad = read_events(s.events_path)
    assert bad == 1
    assert events[-1] == {"utc": NOW, "type": "session_start", "resume": True}


def test_open_completes_a_partial_record_with_a_valid_main_json(tmp_path: Path) -> None:
    s = make(tmp_path)
    good = shot_record(s.allocate_record("shot"))
    torn = shot_record(s.allocate_record("shot"))
    empty = s.allocate_record("missed")
    w = StorageWriter(s.folder, s.events)
    for rec in (good, torn):
        assert w.write_now(rec).ok
    s.close()
    # As if the app stopped before the renames: 0001 complete, 0002 with a torn shot.json.
    for n in (1, 2):
        (s.records_dir / f"000{n}_shot").rename(s.records_dir / f"000{n}_shot.partial")
    main = s.records_dir / "0002_shot.partial" / "shot.json"
    main.write_bytes(main.read_bytes()[:100])
    again = Session.open(s.folder, now=lambda: NOW)
    assert sorted(p.name for p in again.records_dir.iterdir()) == [
        "0001_shot",
        "0002_shot.partial",
        f"000{empty}_missed.partial",
    ]
    events, _ = read_events(again.events_path)
    assert events[-1] == {
        "utc": NOW,
        "type": "record",
        "record": 1,
        "kind": "shot",
        "verdict": "pass",
        "recovered": True,
    }
    assert again.allocate_record("shot") == 4
    again.close()


def test_end_completes_a_pending_partial_record_before_the_counts(tmp_path: Path) -> None:
    s = make(tmp_path)
    rec = shot_record(s.allocate_record("shot"))
    assert StorageWriter(s.folder, s.events).write_now(rec).ok
    (s.records_dir / "0001_shot").rename(s.records_dir / "0001_shot.partial")
    info = s.end()
    assert info.counts.shots == 1 and info.counts.passed == 1
    assert (s.records_dir / "0001_shot").is_dir()


def test_end_with_a_damaged_record_still_ends(tmp_path: Path) -> None:
    """F3: one damaged labels.json must not stop the end of the session."""
    s = make(tmp_path)
    recs = [shot_record(s.allocate_record("shot")) for _ in range(2)]
    w = StorageWriter(s.folder, s.events)
    for rec in recs:
        assert w.write_now(rec).ok
    labels = s.records_dir / "0001_shot" / "labels.json"
    data = json.loads(labels.read_text(encoding="utf-8"))
    del data["history"][0]["source"]
    labels.write_text(json.dumps(data), encoding="utf-8")
    info = s.end()
    assert info.end_utc == NOW and info.counts.shots == 1
    events, _ = read_events(s.events_path)
    assert events[-1]["type"] == "session_end"


def test_failed_end_write_keeps_memory_and_disk_equal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D8: the end changes the data only after session.json is written."""
    s = make(tmp_path)

    def refuse(path: Path, obj: object) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(session_mod, "write_json_atomic", refuse)
    with pytest.raises(OSError):
        s.end(SessionCounts(shots=5))
    assert s.info.end_utc is None and s.info.counts.shots == 0
    assert not s.ended
    monkeypatch.undo()
    assert s.end(SessionCounts(shots=5)).counts.shots == 5


def test_failed_open_releases_the_lock_and_the_event_log(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D8: Session.open closes the event log and releases the lock if session.json fails."""
    s = make(tmp_path)
    s.close()
    real = session_mod.write_json_atomic

    def refuse(path: Path, obj: object) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(session_mod, "write_json_atomic", refuse)
    with pytest.raises(OSError):
        Session.open(s.folder, now=lambda: NOW)
    monkeypatch.setattr(session_mod, "write_json_atomic", real)
    Session.open(s.folder, now=lambda: NOW).close()  # the lock is free again


def test_open_removes_stale_temporary_files(tmp_path: Path) -> None:
    """D8: temporary files of atomic rewrites are removed; orphan .tmp files are kept."""
    s = make(tmp_path)
    rec = shot_record(s.allocate_record("shot"))
    res = StorageWriter(s.folder, s.events).write_now(rec)
    s.close()
    stale = [s.folder / "session.json.1234abcd.tmp", res.path / "labels.json.deadbeef.tmp"]
    for path in stale:
        path.write_text("{", encoding="utf-8")
    orphan_tmp = s.orphans_dir / "2026-12-20T19-30-05-123456Z_a.png.tmp"
    orphan_tmp.write_bytes(b"png")
    Session.open(s.folder, now=lambda: NOW).close()
    assert not any(p.exists() for p in stale)
    assert orphan_tmp.exists()


def test_open_removes_the_temporary_files_of_the_added_files(tmp_path: Path) -> None:
    """Issue #333: a stop of the app during the write of an analysis result or of movement.json
    leaves a temporary file. The next open removes it (format sections 3 and 12.2 step 4). The
    result files and the other files of the record stay."""
    s = make(tmp_path)
    res = StorageWriter(s.folder, s.events).write_now(shot_record(s.allocate_record("shot")))
    s.close()
    left: list[Path] = []

    def stop(tmp: Path, final: Path, data: bytes) -> bool:
        left.append(tmp.with_name(tmp.name.replace(".tmp", ".copy")))
        os.link(tmp, left[-1])  # write_analysis_file removes its own file: keep the content
        raise KeyboardInterrupt

    # The true name of the temporary file of each run comes from write_analysis_file.
    for run in (1, 2):
        with pytest.MonkeyPatch.context() as m:
            m.setattr(results_mod, "_claim", stop)
            with pytest.raises(KeyboardInterrupt):
                write_analysis_file(res.path, lambda n: {"run": n})
        write_analysis_file(res.path, lambda n: {"run": n})
        assert left[-1].name.startswith(f"{analysis_file_name(run)}.")
    stale = [p.rename(p.with_name(p.name.replace(".copy", ".tmp"))) for p in left]
    stale.append(res.path / "movement.json.0badf00d.tmp")
    stale[-1].write_text("{", encoding="utf-8")
    kept = {p.name for p in res.path.iterdir()} - {p.name for p in stale}
    assert {"analysis.json", "analysis_2.json", "shot.json"} <= kept
    Session.open(s.folder, now=lambda: NOW).close()
    assert {p.name for p in res.path.iterdir()} == kept


def test_open_removes_only_the_names_that_the_program_writes(tmp_path: Path) -> None:
    """The name before the identifier is a name of a result file or movement.json, and the
    identifier has 8 hexadecimal digits. A file that a person made stays."""
    s = make(tmp_path)
    res = StorageWriter(s.folder, s.events).write_now(shot_record(s.allocate_record("shot")))
    s.close()
    stale = {
        "analysis.json.0a1b2c3d.tmp",
        "analysis_2.json.0a1b2c3d.tmp",
        "movement.json.0a1b2c3d.tmp",
    }
    kept = {
        "analysis_my_notes.json.old.tmp",
        "analysis_my_notes.json.0a1b2c3d.tmp",
        "analysisX.json.a.b.tmp",
        "analysis_1.json.0a1b2c3d.tmp",  # not a name of a result file: run 1 is analysis.json
        "analysis.json.old.tmp",
        "analysis.json.0a1b2c3d4.tmp",
        "analysis_2.json",
        "analysis.json.tmp",
        "analysis_2.json.bak",
        "movement.json",
        "movement.json.tmp",
        "movement.json.old.tmp",
        "cam_a_0.png.tmp",
    }
    for name in stale | kept:
        (res.path / name).write_text("{", encoding="utf-8")
    before = {p.name for p in res.path.iterdir()}
    removed = session_mod.remove_stale_temp_files(s.folder)
    assert {p.name for p in removed} == stale and len(removed) == len(stale)
    assert {p.name for p in res.path.iterdir()} == before - stale


def test_a_slow_session_json_write_does_not_stop_allocate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D5 / proof P8: the record numbers have their own lock. The write of session.json
    waits until the test has its record number (at most 5 s): allocate runs during it."""
    s = make(tmp_path)
    started = threading.Event()
    release = threading.Event()
    real = session_mod.write_json_atomic

    def slow(path: Path, obj: object) -> None:
        started.set()
        release.wait(5.0)
        real(path, obj)

    monkeypatch.setattr(session_mod, "write_json_atomic", slow)
    t = threading.Thread(target=s.set_players, args=(["A", "B"],))
    t.start()
    assert started.wait(2)
    t0 = time.perf_counter()
    assert s.allocate_record("shot") == 1
    assert time.perf_counter() - t0 < 0.5
    assert t.is_alive()  # the write of session.json still waits
    release.set()
    t.join()
    assert s.info.players == ["A", "B"]
    s.close()


def test_long_data_root_gives_a_warning(tmp_path: Path) -> None:
    """D9: a data root path of more than 150 characters."""
    short = make(tmp_path / "short")
    assert short.warnings == [] and data_root_warning(tmp_path) is None
    deep = tmp_path / ("x" * max(10, 156 - len(str(tmp_path.absolute()))))  # 156 characters
    s = make(deep)
    assert len(s.warnings) == 1 and "characters" in s.warnings[0]
    assert data_root_warning(deep) == s.warnings[0]
    short.close()
    s.close()
