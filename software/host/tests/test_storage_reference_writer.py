"""The commands for reference.json in the storage writer, and the clean-up (shot record format,
section 5.10.5; issue #138). The rules are those of the image label store."""

from __future__ import annotations

import os
import queue
from pathlib import Path

import pytest
from test_storage_annotations_writer import lock_renames, tag
from test_storage_factory import missed_record, shot_record

from flopshot.storage import fileio
from flopshot.storage import reference as rf
from flopshot.storage.labels import new_labels
from flopshot.storage.reference import EMPTY, ConflictError, Device, ReferenceValue
from flopshot.storage.session import Session
from flopshot.storage.writer import StorageWriter, WriteResult, WriteState

T1 = "2026-12-27T15:04:05.123456Z"
T2 = "2026-12-27T15:04:09.000000Z"
NAME = "reference.json of record 1"


@pytest.fixture
def session(tmp_path: Path):
    s = Session.create(tmp_path, "reference", computer="PC")
    yield s
    s.close()


@pytest.fixture
def no_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("time.sleep", lambda s: None)


def drain(w: StorageWriter) -> list[WriteResult]:
    out = []
    while True:
        try:
            out.append(w.results.get_nowait())
        except queue.Empty:
            return out


def entry(speed: float = 100.0) -> rf.Command:
    values = {"ball_speed": ReferenceValue(speed, "mph", "measured")}
    return rf.set_values(EMPTY, values, utc=T1, source="manual", device=Device(), ball=None)


def test_a_command_is_applied_after_its_record(session: Session) -> None:
    w = StorageWriter(session.folder, session.events).start()
    w.submit(shot_record(session.allocate_record("shot")))
    w.submit(missed_record(session.allocate_record("missed")))
    first = entry()
    a = w.submit_reference_command(1, "shot", first)
    second = rf.undo(rf.apply_command(EMPTY, first), utc=T2, history_source="manual")
    b = w.submit_reference_command(1, "shot", second)
    c = w.submit_reference_command(2, "missed", entry(90.0))
    assert a.result(10).state.values["ball_speed"].value == 100.0
    assert b.result(10).state.reading == "none"
    assert c.result(10).state.values["ball_speed"].value == 90.0
    assert w.close(10)
    shot, missed, task, _, other = drain(w)
    assert shot.ok and missed.ok
    assert task.ok and task.kind == "task" and task.state is WriteState.WRITTEN
    assert task.name == NAME and task.number == 1 and task.value == a.result()
    assert other.name == "reference.json of record 2"
    assert rf.read_reference(shot.path).reference == b.result()
    assert rf.read_reference(missed.path).reference == c.result()


def test_an_error_goes_to_the_future_and_to_the_result(session: Session) -> None:
    w = StorageWriter(session.folder, session.events).start()
    w.submit(shot_record(session.allocate_record("shot")))
    first = w.submit_reference_command(1, "shot", entry()).result(10)
    with pytest.raises(ConflictError):
        w.submit_reference_command(1, "shot", entry(90.0)).result(10)
    with pytest.raises(FileNotFoundError):
        w.submit_reference_command(2, "shot", entry()).result(10)
    assert w.close(10)
    results = drain(w)
    assert [r.ok for r in results] == [True, True, False, False]
    assert "ConflictError" in (results[2].error or "")
    assert rf.read_reference(session.records_dir / "0001_shot").reference == first
    with pytest.raises(RuntimeError, match="closed"):
        w.submit_reference_command(1, "shot", entry())


def test_the_commands_wait_for_the_pending_rename_in_order(
    session: Session, monkeypatch: pytest.MonkeyPatch, no_sleep: None
) -> None:
    state = lock_renames(monkeypatch)
    w = StorageWriter(session.folder, session.events).start()
    w.submit(shot_record(session.allocate_record("shot")))
    first = entry()
    a = w.submit_reference_command(1, "shot", first)
    b = w.submit_annotation_command(1, "shot", tag())
    w.submit_labels(1, "shot", new_labels("7i", None, None, T1))
    clear = rf.clear(rf.apply_command(EMPTY, first), utc=T2, history_source="browser")
    c = w.submit_reference_command(1, "shot", clear)
    assert w.wait_idle(10)
    assert not a.done() and not b.done() and not c.done()
    pending = drain(w)
    assert [r.state for r in pending] == [WriteState.RENAME_PENDING] * 5
    assert pending[1].name == NAME and "reference.json" in pending[1].warnings[0]
    assert not (session.records_dir / "0001_shot.partial" / rf.REFERENCE_FILE).exists()
    state["locked"] = False
    w.submit_task(lambda: None, name="next")  # the writer tries the rename before it
    assert a.result(10).state.reading == "values"
    assert [it.tag for it in b.result(10).items] == ["dark"]
    assert c.result(10).state.reading == "none"
    assert w.close(10)
    assert [r.name for r in drain(w)] == [
        "labels.json of record 1",
        NAME,
        "annotations.json of record 1",
        NAME,
        None,
        "next",
    ]
    final = session.records_dir / "0001_shot"
    assert rf.read_reference(final).reference == c.result()


def test_a_folder_that_stays_partial_gets_no_reference_data(
    session: Session, monkeypatch: pytest.MonkeyPatch, no_sleep: None
) -> None:
    lock_renames(monkeypatch)
    w = StorageWriter(session.folder, session.events).start()
    w.submit(shot_record(session.allocate_record("shot")))
    future = w.submit_reference_command(1, "shot", entry())
    assert w.close(10)
    with pytest.raises(RuntimeError, match="not written"):
        future.result(1)
    partial = session.records_dir / "0001_shot.partial"
    assert partial.is_dir()
    assert not list(partial.glob(f"{rf.REFERENCE_FILE}*"))
    assert any(not r.ok and r.name == NAME for r in drain(w))


def test_a_rename_that_fails_with_another_error_ends_the_waiting_commands(
    session: Session, monkeypatch: pytest.MonkeyPatch, no_sleep: None
) -> None:
    errors: list[OSError] = [PermissionError(13, "Access is denied (simulated)")]
    real = os.rename

    def rename(src, dst):  # noqa: ANN001
        if Path(src).name.endswith(".partial"):
            raise errors[0]
        real(src, dst)

    monkeypatch.setattr(fileio.os, "rename", rename)
    w = StorageWriter(session.folder, session.events).start()
    w.submit(shot_record(session.allocate_record("shot")))
    a = w.submit_reference_command(1, "shot", entry())
    b = w.submit_annotation_command(1, "shot", tag())
    assert w.wait_idle(10)
    assert not a.done() and not b.done()
    errors[0] = OSError(5, "input/output error (simulated)")
    w.submit_task(lambda: None, name="next")  # the writer tries the rename before it
    for future in (a, b):  # before the close
        with pytest.raises(RuntimeError, match="stays .partial"):
            future.result(10)
    assert w.close(10)
    partial = session.records_dir / "0001_shot.partial"
    assert partial.is_dir() and not (partial / rf.REFERENCE_FILE).exists()
    failed = [r.name for r in drain(w) if not r.ok and r.error and "not written" in r.error]
    assert failed == [NAME, "annotations.json of record 1"]


def test_bad_arguments_are_refused_at_the_submit(session: Session) -> None:
    w = StorageWriter(session.folder, session.events).start()
    with pytest.raises(ValueError):
        w.submit_reference_command(1, "calibration", entry())
    with pytest.raises(TypeError):
        w.submit_reference_command(1, "shot", tag())  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        w.submit_annotation_command(1, "shot", entry())  # type: ignore[arg-type]
    assert w.close(10)


def test_open_removes_the_temporary_file_of_a_stop(tmp_path: Path) -> None:
    s = Session.create(tmp_path, "reference", computer="PC")
    res = StorageWriter(s.folder, s.events).write_now(shot_record(s.allocate_record("shot")))
    new = rf.write_command(res.path, entry())
    s.close()
    stale = res.path / "reference.json.deadbeef.tmp"
    stale.write_text("{", encoding="utf-8")
    Session.open(s.folder).close()
    assert not stale.exists()
    assert rf.read_reference(res.path).reference == new
