"""The recovery of a session after a stop of the app (issue #428, storage/recovery.py).

The first tests stop a real process in each phase of a record write (``crash_child.py``)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import crash_child
import pytest
from crash_child import FILES, NEW_NOTE, NEW_PLAYER, RECORD_PHASES, REWRITE_PHASES
from test_storage_factory import missed_record, shot_record

from flopshot.storage import labels as lb
from flopshot.storage import recovery
from flopshot.storage import session as session_mod
from flopshot.storage.lock import SessionLock
from flopshot.storage.model import SessionNotes
from flopshot.storage.reader import (
    compute_counts,
    read_events,
    read_labels,
    read_record,
    read_session,
    read_session_info,
)
from flopshot.storage.recovery import (
    complete_session,
    end_open_session,
    find_open_sessions,
    last_activity_utc,
    read_earlier_records,
)
from flopshot.storage.session import Session, SessionInUseError
from flopshot.storage.writer import StorageWriter

START = datetime(2026, 12, 20, 19, 0, 0, tzinfo=UTC)
T0 = "2026-12-20T19:32:05.000000Z"
LATER = "2026-12-24T08:00:00.000000Z"


def crash(tmp_path: Path, phase: str) -> Path:
    """Run the child until it stops in ``phase``; the session folder."""
    done = subprocess.run(
        [sys.executable, crash_child.__file__, str(tmp_path), phase],
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert done.returncode == crash_child.EXIT_CODE, done.stderr
    (folder,) = tmp_path.iterdir()
    return folder


def write(session: Session, *records) -> None:
    writer = StorageWriter(session.folder, session.events)
    for record in records:
        assert writer.write_now(record).ok


def make(root: Path, name: str = "s", start: datetime = START, **kw) -> Session:
    return Session.create(root, name, computer="PC", now=lambda: T0, start=start, **kw)


def crashed(root: Path, name: str = "s", records: int = 1, start: datetime = START, **kw) -> Path:
    """A session with records and no end, closed as after a crash."""
    s = make(root, name, start, **kw)
    write(s, *(shot_record(s.allocate_record("shot")) for _ in range(records)))
    s.close()
    return s.folder


def to_partial(folder: Path, number: int) -> None:
    done = folder / "records" / f"{number:04d}_shot"
    done.rename(done.with_name(done.name + ".partial"))


# ------------------------------------------------------------ a stop in each phase


@pytest.mark.parametrize("phase", RECORD_PHASES)
def test_a_stop_in_each_phase_of_a_record_write(tmp_path: Path, phase: str) -> None:
    complete = RECORD_PHASES[phase]
    folder = crash(tmp_path, phase)
    before = read_session(folder)  # what a reader sees after the crash
    assert before.info.end_utc is None
    for ref in before.records:
        read_record(ref.path, load_images=True)  # no damaged record is visible

    (offer,) = find_open_sessions(tmp_path)
    assert offer.folder == folder and offer.records + offer.partial == 2
    complete_session(folder, now=lambda: LATER)
    (offer,) = find_open_sessions(tmp_path)
    assert (offer.records, offer.partial) == ((2, 0) if complete else (1, 1))

    data = read_session(folder)
    assert [r.number for r in data.records] == ([1, 2] if complete else [1])
    assert [r.path.name for r in data.partial] == ([] if complete else ["0002_shot.partial"])
    for ref in data.records:
        record = read_record(ref.path, load_images=True)
        assert record.number == ref.number and record.radar.samples is not None
        assert {p.name for p in ref.path.iterdir()} == set(FILES)
    assert compute_counts(folder).shots == len(data.records)
    assert data.bad_event_lines == (1 if phase == "torn-event" else 0)
    recovered = [e["record"] for e in data.events if e.get("recovered")]
    was_partial = [r.number for r in before.partial]
    assert recovered == (was_partial if complete else [])

    # The user ends the session (in a copy): the end is not earlier than a complete record.
    copy = Path(shutil.copytree(folder, tmp_path / "copy" / folder.name))
    end_utc = end_open_session(copy, now=lambda: LATER).end_utc
    assert end_utc == (crash_child.SECOND_UTC if complete else crash_child.EVENT_UTC)
    created = [read_record(ref.path).created_utc for ref in read_session(copy).records]
    assert len(created) == len(data.records) and all(end_utc >= utc for utc in created)

    # The session continues: the number is not used again, and a new record is written.
    again = Session.open(folder, now=lambda: LATER)
    assert again.allocate_record("shot") == 3
    write(again, shot_record(3))
    info = again.end()
    assert info.counts.shots == (3 if complete else 2)
    data = read_session(folder)
    assert [r.number for r in data.records] == ([1, 2, 3] if complete else [1, 3])
    assert [e["type"] for e in data.events][-3:] == ["session_start", "record", "session_end"]
    assert find_open_sessions(tmp_path) == []


@pytest.mark.parametrize("phase", REWRITE_PHASES)
def test_a_stop_in_a_rewrite_leaves_the_old_or_the_new_file(tmp_path: Path, phase: str) -> None:
    new = REWRITE_PHASES[phase]
    folder = crash(tmp_path, phase)
    record = folder / "records" / "0001_shot"
    assert (len(list(folder.rglob("*.tmp"))) == 1) is (not new)
    (offer,) = find_open_sessions(tmp_path)
    assert (offer.records, offer.partial) == (1, 0)
    again = Session.open(folder, now=lambda: LATER)
    assert not list(folder.rglob("*.tmp"))
    if phase.startswith("labels"):
        assert read_labels(record).note == (NEW_NOTE if new else "")
    else:
        assert again.info.players == (["Ann", NEW_PLAYER] if new else ["Ann"])
    read_record(record, load_images=True)
    assert again.allocate_record("shot") == 2
    again.close()


# ------------------------------------------------------------ find


def test_find_gives_the_sessions_with_no_end_the_newest_first(tmp_path: Path) -> None:
    old = crashed(tmp_path, "old", 2, players=["Ann"])
    new = crashed(tmp_path, "new", 1, start=START.replace(day=21))
    to_partial(new, 1)
    make(tmp_path, "ended").end()
    running = make(tmp_path, "running")
    synthetic = crashed(
        tmp_path, "played", 0, start=START.replace(day=1), extra={"synthetic": {"seed": 7}}
    )
    (tmp_path / "calibrations").mkdir()  # the calibration store
    (tmp_path / "notes.txt").write_text("x", encoding="utf-8")
    found = find_open_sessions(tmp_path)
    assert [s.folder for s in found] == [new, old, synthetic]
    assert (found[0].name, found[0].records, found[0].partial) == ("new", 0, 1)
    assert (found[1].name, found[1].records, found[1].partial) == ("old", 2, 0)
    assert found[1].players == ("Ann",) and found[1].start_utc == "2026-12-20T19:00:00.000000Z"
    assert [s.synthetic for s in found] == [False, False, True]
    running.close()
    assert running.folder in [s.folder for s in find_open_sessions(tmp_path)]


def test_find_skips_a_damaged_session(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    good = crashed(tmp_path, "good")
    texts = {
        "empty": "",
        "torn": '{"format": "flopshot-se',
        "other": '{"format": "x", "format_version": 1}',
        "later": '{"format": "flopshot-session", "format_version": 99}',
        "fields": '{"format": "flopshot-session", "format_version": 1}',
    }
    for name, text in texts.items():
        (tmp_path / name).mkdir()
        (tmp_path / name / "session.json").write_text(text, encoding="utf-8")
    (tmp_path / "binary").mkdir()
    (tmp_path / "binary" / "session.json").write_bytes(b"\xff\x00\xfe")
    assert [s.folder for s in find_open_sessions(tmp_path)] == [good]
    left_out = " ".join(r.getMessage() for r in caplog.records)
    assert all(f"session {name} is left out" in left_out for name in [*texts, "binary"])
    assert find_open_sessions(tmp_path / "no-such-folder") == []


def test_find_reads_only_session_json_of_an_ended_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A data root with many sessions: no record list and no lock for a session with an end."""
    for i in range(5):
        make(tmp_path, f"s{i}").end()

    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("not for an ended session")

    monkeypatch.setattr(recovery, "list_records", refuse)
    monkeypatch.setattr(SessionLock, "acquire", refuse)
    assert find_open_sessions(tmp_path) == []


# ------------------------------------------------------------ complete


def test_complete_does_not_end_or_start_the_session(tmp_path: Path) -> None:
    folder = crashed(tmp_path, records=2)
    to_partial(folder, 2)
    before = (folder / "session.json").read_bytes()
    assert complete_session(folder, now=lambda: LATER) == [2]
    assert (folder / "session.json").read_bytes() == before
    events, _ = read_events(folder / "events.jsonl")
    assert events[-1] == {
        "utc": LATER, "type": "record", "record": 2, "kind": "shot", "verdict": "pass",
        "recovered": True,
    }  # fmt: skip
    size = (folder / "events.jsonl").stat().st_size
    assert complete_session(folder) == []  # nothing more to do: no change of the files
    assert (folder / "events.jsonl").stat().st_size == size


@pytest.mark.parametrize("action", [complete_session, end_open_session])
def test_complete_and_end_remove_the_temporary_files(tmp_path: Path, action) -> None:
    """The temporary files that a stop in a rewrite left (format section 3)."""
    folder = crashed(tmp_path, records=2)
    to_partial(folder, 2)
    left = [folder / "session.json.1a.tmp", folder / "records" / "0001_shot" / "labels.json.2b.tmp"]
    for path in left:
        path.write_text('{"format', encoding="utf-8")
    action(folder)
    assert not list(folder.rglob("*.tmp"))
    assert [r.number for r in read_session(folder).records] == [1, 2]


def test_complete_and_end_refuse_a_session_in_use(tmp_path: Path) -> None:
    s = make(tmp_path)
    s.allocate_record("shot")
    with pytest.raises(SessionInUseError):
        complete_session(s.folder)
    with pytest.raises(SessionInUseError):
        end_open_session(s.folder)
    s.close()
    assert complete_session(s.folder) == []  # the record is not complete


# ------------------------------------------------------------ end


def test_end_uses_the_time_of_the_last_event(tmp_path: Path) -> None:
    folder = crashed(tmp_path, records=2)
    s = end_open_session(folder, now=lambda: LATER)
    assert s.end_utc == T0 and s.counts.shots == 2
    assert read_session_info(folder).end_utc == T0
    events, _ = read_events(folder / "events.jsonl")
    assert events[-1] == {"utc": T0, "type": "session_end", "recovered": True}
    SessionLock.acquire(folder).release()  # the lock is free
    with pytest.raises(ValueError, match="has an end"):
        end_open_session(folder)
    assert read_events(folder / "events.jsonl")[0] == events


def test_end_does_not_use_the_time_of_the_recovery(tmp_path: Path) -> None:
    """The completion adds events with the present time: they are not the end of the session.
    The record that it completed counts with its own time."""
    folder = crashed(tmp_path, records=2)
    to_partial(folder, 2)
    main = folder / "records" / "0002_shot.partial" / "shot.json"
    data = json.loads(main.read_text(encoding="utf-8"))
    data["created_utc"] = "2026-12-20T19:40:00.000000Z"  # later than the last event
    main.write_text(json.dumps(data), encoding="utf-8")
    assert complete_session(folder, now=lambda: LATER) == [2]
    info = end_open_session(folder, now=lambda: LATER)
    assert info.end_utc == "2026-12-20T19:40:00.000000Z" and info.counts.shots == 2


def test_end_ignores_the_error_of_a_refused_completion(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = crashed(tmp_path)
    to_partial(folder, 1)

    def refuse(*args: object, **kwargs: object) -> None:
        raise PermissionError("in use by an antivirus")

    with monkeypatch.context() as m:
        m.setattr(session_mod, "rename_with_retry", refuse)
        assert complete_session(folder, now=lambda: LATER) == []
    assert read_events(folder / "events.jsonl")[0][-1]["type"] == "error"
    assert end_open_session(folder, now=lambda: LATER).end_utc == T0


def set_created(folder: Path, number: int, utc: object) -> None:
    main = folder / "records" / f"{number:04d}_shot" / "shot.json"
    data = json.loads(main.read_text(encoding="utf-8"))
    main.write_text(json.dumps({**data, "created_utc": utc}), encoding="utf-8")


def test_end_uses_the_latest_time_of_the_records_and_the_events(tmp_path: Path) -> None:
    """A record counts without its event (a stop between the rename and the event, or lost
    events), and the order of the lines does not count (a correction of the clock)."""
    folder = crashed(tmp_path, records=3)
    set_created(folder, 1, "2026-12-20T19:40:00.000000Z")
    set_created(folder, 2, "not a time")
    (folder / "records" / "0003_shot" / "shot.json").write_text("{", encoding="utf-8")
    events = folder / "events.jsonl"
    events.write_text("", encoding="utf-8")
    assert last_activity_utc(folder) == "2026-12-20T19:40:00.000000Z"
    times = ("2026-12-20T20:00:00.000000Z", "2026-12-20T19:59:00.000000Z")
    lines = [json.dumps({"utc": utc, "type": "state", "record": {}}) for utc in times]
    events.write_text("\n".join(lines) + "\n", encoding="utf-8")
    assert last_activity_utc(folder) == times[0]
    assert end_open_session(folder, now=lambda: LATER).end_utc == times[0]


def test_end_of_a_session_without_events(tmp_path: Path) -> None:
    folder = crashed(tmp_path, records=0)
    (folder / "events.jsonl").write_text('{"utc": "bad", "type": "state"}\n{"ut', encoding="utf-8")
    assert end_open_session(folder).end_utc == "2026-12-20T19:00:00.000000Z"  # its start
    assert read_events(folder / "events.jsonl")[1] == 1  # the cut line stays one bad line


# ------------------------------------------------------------ the data for a continue


def test_read_earlier_records(tmp_path: Path) -> None:
    s = make(tmp_path)
    first, second = (shot_record(s.allocate_record("shot")) for _ in range(2))
    first.controller_settings = {"flash_count": 3, "radar_pre_ms": 100}
    second.controller_settings = {"flash_count": 3, "radar_pre_ms": 100}
    last = missed_record(s.allocate_record("missed"))
    last.labels = lb.new_labels("PW", "radar", "Pete", T0)
    s.events.controller("connect", 1, {"t": "hello", "boot": 77})
    write(s, first, second)
    s.events.controller("disconnect", 1, None)
    s.events.controller("restart", 2, {"t": "hello", "boot": 88})
    s.events.settings("controller", "flash_count", 3, 5)
    write(s, last)
    s.allocate_record("shot")  # not complete
    s.close()
    (s.records_dir / "0001_shot" / "shot.json").write_text("{", encoding="utf-8")  # damaged
    earlier = read_earlier_records(s.folder)
    assert [(r.number, r.kind) for r in earlier.records] == [(2, "shot"), (3, "missed")]
    assert earlier.records[0].radar.samples is None  # only the JSON files
    assert (earlier.club, earlier.ball, earlier.player) == ("PW", "radar", "Pete")
    assert (earlier.boot, earlier.boot_id) == (2, 88)
    assert earlier.controller_settings == {"flash_count": 5, "radar_pre_ms": 100}


@pytest.mark.parametrize("number", [[1], {"a": 1}, "1", None, 1.5])
def test_read_earlier_records_ignores_an_event_with_a_bad_record(
    tmp_path: Path, number: object
) -> None:
    s = make(tmp_path)
    record = shot_record(s.allocate_record("shot"))
    record.controller_settings = {"flash_count": 3}
    write(s, record)
    s.events.append("record", record=number, kind="shot", verdict="pass")
    s.close()
    earlier = read_earlier_records(s.folder)
    assert [r.number for r in earlier.records] == [1]
    assert earlier.controller_settings == {"flash_count": 3}


def test_read_earlier_records_of_an_empty_session(tmp_path: Path) -> None:
    folder = crashed(tmp_path, records=0, notes=SessionNotes(ball="marked"))
    earlier = read_earlier_records(folder)
    assert earlier.records == () and earlier.ball == "marked" and earlier.club is None
    assert (earlier.boot, earlier.boot_id, earlier.controller_settings) == (0, None, None)
