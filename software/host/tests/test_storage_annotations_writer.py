"""The image label store in the storage writer and the clean-up (format section 5.9.9).

The storage writer applies one command of the image label store in its thread, in queue order;
a command waits for a pending rename of its record; the temporary files are removed when a
session opens again.
"""

from __future__ import annotations

import os
import queue
import time
from pathlib import Path

import pytest
from test_storage_factory import shot_record

from flopshot.storage import annotations as an
from flopshot.storage import fileio
from flopshot.storage.annotations import Annotations, ConflictError, NewBall, NewTag
from flopshot.storage.session import Session
from flopshot.storage.writer import StorageWriter, WriteResult, WriteState

FIXED = "2026-12-20T19:30:40.000000Z"
T1 = "2026-12-20T19:31:00.000000Z"
T2 = "2026-12-20T19:31:01.000000Z"


@pytest.fixture
def session(tmp_path: Path):
    s = Session.create(tmp_path, "labels", computer="PC", now=lambda: FIXED)
    yield s
    s.close()


@pytest.fixture
def no_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(time, "sleep", lambda s: None)


def drain(w: StorageWriter) -> list[WriteResult]:
    out = []
    while True:
        try:
            out.append(w.results.get_nowait())
        except queue.Empty:
            return out


def tag(utc: str = T1, name: str = "dark") -> an.Command:
    return an.add_items(
        Annotations(),
        source="human",
        source_version=None,
        camera="a",
        frame=0,
        items=[NewTag(name)],
        utc=utc,
    )


def lock_renames(monkeypatch: pytest.MonkeyPatch) -> dict[str, bool]:
    state = {"locked": True}
    real = os.rename

    def rename(src, dst):  # noqa: ANN001
        if state["locked"] and Path(src).name.endswith(".partial"):
            raise PermissionError(13, "Access is denied (simulated)")
        real(src, dst)

    monkeypatch.setattr(fileio.os, "rename", rename)
    return state


def test_a_command_is_applied_in_the_writer_after_its_record(session: Session) -> None:
    w = StorageWriter(session.folder, session.events).start()
    w.submit(shot_record(session.allocate_record("shot")))
    future = w.submit_annotation_command(1, "shot", tag())
    new = future.result(10)
    assert [it.tag for it in new.items] == ["dark"]
    assert w.close(10)
    shot, task = drain(w)
    assert shot.ok
    assert task.ok and task.kind == "task" and task.state is WriteState.WRITTEN
    assert task.name == "annotations.json of record 1"
    assert task.value == new
    assert an.read_annotations(shot.path).annotations == new


def test_a_conflict_gives_the_exception_and_a_failed_result(session: Session) -> None:
    w = StorageWriter(session.folder, session.events).start()
    w.submit(shot_record(session.allocate_record("shot")))
    a = w.submit_annotation_command(
        1,
        "shot",
        an.add_items(
            Annotations(),
            source="finder",
            source_version="classic 0.1.0",
            camera="a",
            frame=0,
            items=[NewBall(10, 10, 5)],
            utc=T1,
        ),
    ).result(10)
    w.submit_annotation_command(1, "shot", an.remove(a, [1], T2)).result(10)
    stale = w.submit_annotation_command(1, "shot", an.remove(a, [1], T2))
    with pytest.raises(ConflictError):
        stale.result(10)
    missing = w.submit_annotation_command(2, "shot", tag())
    with pytest.raises(FileNotFoundError):
        missing.result(10)
    assert w.close(10)
    results = drain(w)
    assert [r.ok for r in results] == [True, True, True, False, False]
    assert "ConflictError" in (results[3].error or "")
    with pytest.raises(RuntimeError):
        w.submit_annotation_command(1, "shot", tag())


def test_a_command_waits_for_the_pending_rename(
    session: Session, monkeypatch: pytest.MonkeyPatch, no_sleep: None
) -> None:
    state = lock_renames(monkeypatch)
    w = StorageWriter(session.folder, session.events).start()
    w.submit(shot_record(session.allocate_record("shot")))
    first = w.submit_annotation_command(1, "shot", tag(T1, "dark"))
    second = w.submit_annotation_command(1, "shot", tag(T2, "glare"))
    assert w.wait_idle(10)
    assert not first.done() and not second.done()
    pending = drain(w)
    assert [r.state for r in pending] == [WriteState.RENAME_PENDING] * 3
    assert not (session.records_dir / "0001_shot.partial" / an.FILE_NAME).exists()
    state["locked"] = False
    w.submit_task(lambda: None, name="next")  # the writer tries the rename before it
    assert [it.tag for it in first.result(10).items] == ["dark"]
    assert [it.tag for it in second.result(10).items] == ["dark", "glare"]
    assert w.close(10)
    results = drain(w)
    assert [(r.kind, r.state) for r in results] == [
        ("task", WriteState.WRITTEN),
        ("task", WriteState.WRITTEN),
        ("shot", WriteState.WRITTEN),
        ("task", WriteState.WRITTEN),
    ]
    final = session.records_dir / "0001_shot"
    assert len(an.read_annotations(final).annotations.items) == 2


def test_a_folder_that_stays_partial_gets_no_annotations(
    session: Session, monkeypatch: pytest.MonkeyPatch, no_sleep: None
) -> None:
    lock_renames(monkeypatch)
    w = StorageWriter(session.folder, session.events).start()
    w.submit(shot_record(session.allocate_record("shot")))
    future = w.submit_annotation_command(1, "shot", tag())
    assert w.close(10)
    with pytest.raises(RuntimeError, match="not written"):
        future.result(1)
    partial = session.records_dir / "0001_shot.partial"
    assert partial.is_dir()
    assert not (partial / an.FILE_NAME).exists()
    assert any(not r.ok and r.name == "annotations.json of record 1" for r in drain(w))


def test_bad_arguments_are_refused_at_the_submit(session: Session) -> None:
    w = StorageWriter(session.folder, session.events).start()
    with pytest.raises(ValueError):
        w.submit_annotation_command(1, "calibration", tag())
    with pytest.raises(TypeError):
        w.submit_annotation_command(1, "shot", {"items": []})  # type: ignore[arg-type]
    assert w.close(10)


def test_open_removes_the_temporary_files_of_annotations(tmp_path: Path) -> None:
    s = Session.create(tmp_path, "labels", computer="PC", now=lambda: FIXED)
    res = StorageWriter(s.folder, s.events).write_now(shot_record(s.allocate_record("shot")))
    an.write_command(res.path, tag())
    s.close()
    stale = res.path / "annotations.json.deadbeef.tmp"
    stale.write_text("{", encoding="utf-8")
    Session.open(s.folder, now=lambda: T1).close()
    assert not stale.exists()
    assert (res.path / an.FILE_NAME).exists()
