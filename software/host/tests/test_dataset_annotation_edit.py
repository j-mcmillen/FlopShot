"""AnnotationEditor: the path of a change of the image labels (format section 5.9.9).

A record of a different session is written under the session lock; a record of the running
session goes through its storage writer (``RunningSession.submit_annotation_command``), also
through the core (``EditRecordAnnotations``) and the proxy of the shot browser.
"""

from __future__ import annotations

from concurrent.futures import Future
from pathlib import Path
from typing import Any

import pytest
from core_rig import Rig
from dataset_rig import add_shot, make_session
from test_storage_factory import shot_record

from flopshot.core import commands as cmd
from flopshot.dataset.annotation_edit import AnnotationEditor
from flopshot.storage import annotations as an
from flopshot.storage.annotations import Annotations, NewBall, NewTag
from flopshot.storage.lock import SessionLock
from flopshot.storage.session import Session
from flopshot.storage.writer import StorageWriter, WriteState
from flopshot.ui.browser_api import ProxyRunningSession

T1 = "2026-12-21T10:00:00.000000Z"
T2 = "2026-12-21T10:00:01.000000Z"
FIXED = "2026-12-20T19:30:40.000000Z"


def tag(name: str = "glare", utc: str = T1) -> an.Command:
    return an.add_items(
        Annotations(),
        source="human",
        source_version=None,
        camera="a",
        frame=0,
        items=[NewTag(name)],
        utc=utc,
    )


def ball(utc: str = T1) -> an.Command:
    return an.add_items(
        Annotations(),
        source="finder",
        source_version="classic 0.1.0",
        camera="a",
        frame=0,
        items=[NewBall(100, 100, 40)],
        utc=utc,
    )


@pytest.fixture
def other(tmp_path: Path) -> tuple[Path, Path]:
    session = make_session(tmp_path)
    return session, add_shot(session, 1, payload=True)


def test_a_different_session_is_written_under_the_lock(other: tuple[Path, Path]) -> None:
    session, record = other
    editor = AnnotationEditor()
    result = editor.submit(session, 1, "shot", record, tag())
    assert result.ok and len(result.written) == 1 and result.written[0].folder == record
    assert result.utc == T1
    read = editor.read(record)
    assert [it.tag for it in read.annotations.items] == ["glare"]
    # The lock is free again.
    SessionLock.acquire(session).release()


def test_a_locked_session_is_not_changed(other: tuple[Path, Path]) -> None:
    session, record = other
    lock = SessionLock.acquire(session)
    try:
        result = AnnotationEditor().submit(session, 1, "shot", record, tag())
    finally:
        lock.release()
    assert not result.ok
    assert "open in a FlopShot app" in result.text
    assert not (record / an.FILE_NAME).exists()


def test_a_conflict_gives_a_text_for_the_user(other: tuple[Path, Path]) -> None:
    session, record = other
    editor = AnnotationEditor()
    assert editor.submit(session, 1, "shot", record, ball()).ok
    a = editor.read(record).annotations
    assert editor.submit(session, 1, "shot", record, an.remove(a, [1], T2)).ok
    result = editor.submit(session, 1, "shot", record, an.remove(a, [1], T2))
    assert not result.ok
    assert "changed after they were read" in result.text
    bad = editor.submit(session, 1, "shot", record.with_name("0009_shot"), tag())
    assert not bad.ok and "record 1" in bad.text


class WriterSession:
    """A running session with a real storage writer (as the core gives the command to it)."""

    def __init__(self, session: Session) -> None:
        self.folder = session.folder
        self.writer = StorageWriter(session.folder, session.events).start()
        self.calls: list[int] = []

    def submit_labels(self, number: int, kind: str, labels: Any) -> None:
        raise AssertionError("not used")

    def submit_annotation_command(self, number: int, kind: str, command: Any) -> Future[Any]:
        self.calls.append(number)
        return self.writer.submit_annotation_command(number, kind, command)


@pytest.fixture
def running(tmp_path: Path):
    s = Session.create(tmp_path, "now", computer="PC", now=lambda: FIXED)
    w = WriterSession(s)
    res = w.writer.write_now(shot_record(s.allocate_record("shot")))
    assert res.state is WriteState.WRITTEN
    yield s, w, res.path
    w.writer.close(10)
    s.close()


def test_the_running_session_goes_through_its_storage_writer(running: Any) -> None:
    session, w, record = running
    editor = AnnotationEditor(w)
    result = editor.submit(session.folder, 1, "shot", record, ball())
    assert result.ok and result.written and w.calls == [1]
    a = editor.read(record).annotations
    stale = an.remove(a, [1], T2)
    assert editor.submit(session.folder, 1, "shot", record, stale).ok
    again = editor.submit(session.folder, 1, "shot", record, stale)
    assert not again.ok and "changed after they were read" in again.text
    # The lock of the running session is not taken (the writer is the one path).
    assert w.calls == [1, 1, 1]


def test_a_command_that_waits_gives_submitted(running: Any) -> None:
    session, _, record = running

    class Slow:
        folder = session.folder

        def submit_labels(self, number: int, kind: str, labels: Any) -> None: ...

        def submit_annotation_command(self, number: int, kind: str, command: Any) -> Future[Any]:
            return Future()

    editor = AnnotationEditor(Slow())
    editor.timeout_s = 0.01
    result = editor.submit(session.folder, 1, "shot", record, tag())
    assert result.ok and result.submitted and not result.written


def test_a_session_that_ended_gives_an_error(running: Any) -> None:
    session, w, record = running
    w.writer.close(10)
    result = AnnotationEditor(w).submit(session.folder, 1, "shot", record, tag())
    assert not result.ok and "not sent" in result.text


def test_the_core_gives_the_command_to_its_storage_writer(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    rig.ready()
    t = 5.0
    rig.frame("a", t + 31e-6 + 0.03)
    rig.frame("b", t + 31e-6 + 0.03)
    rig.feed(rig.lines(1, t), at_s=t + 0.2)
    rig.written()
    fake = rig.writer
    record = rig.session.records_dir / "0001_shot"

    def submit_annotation_command(number: int, kind: str, command: Any) -> Future[Any]:
        future: Future[Any] = Future()

        def run() -> None:  # flush() runs it as the writer thread would
            try:
                future.set_result(an.write_command(record, command))
            except Exception as exc:
                future.set_exception(exc)

        fake.task_names.append(f"annotations.json of record {number}")
        fake.queue.append(("annotations", run))
        return future

    fake.submit_annotation_command = submit_annotation_command  # type: ignore[attr-defined]
    done: Future[Any] = Future()
    folder = rig.session.folder
    rig.core.handle(cmd.EditRecordAnnotations(1, "shot", tag(), done, folder=folder))
    assert not done.done()  # the core does not write
    rig.written()
    assert [it.tag for it in done.result(1).items] == ["glare"]
    # A writer without the method: the future gets the error, the core warns.
    del fake.submit_annotation_command  # type: ignore[attr-defined]
    failed: Future[Any] = Future()
    rig.core.handle(cmd.EditRecordAnnotations(1, "shot", tag("dark", T2), failed, folder=folder))
    with pytest.raises(RuntimeError):
        failed.result(1)
    assert any("image labels of record 1" in m for m in rig.messages("warning"))
    # Fix of finding 9: a command without the folder of the running session is refused.
    fake.submit_annotation_command = submit_annotation_command  # type: ignore[attr-defined]
    for other in (None, folder.parent / "2026-12-20_190000_other"):
        refused: Future[Any] = Future()
        rig.core.handle(cmd.EditRecordAnnotations(1, "shot", tag("dark", T2), refused, other))
        with pytest.raises(ValueError, match="not for the running session"):
            refused.result(1)
    assert not fake.queue


def test_the_proxy_of_the_browser_sends_the_command_to_the_core(tmp_path: Path) -> None:
    posted: list[Any] = []
    sent: list[Any] = []
    proxy = ProxyRunningSession(
        tmp_path,
        lambda fn, keep=False: posted.append(fn),
        lambda c: sent.append(c) or True,
        lambda number, why: None,
    )
    future = proxy.submit_annotation_command(3, "shot", "a command")
    assert not sent  # only posted: the UI thread sends it
    posted.pop()()
    (command,) = sent
    assert isinstance(command, cmd.EditRecordAnnotations)
    assert (command.number, command.kind, command.command) == (3, "shot", "a command")
    assert command.done is future
    assert command.folder == tmp_path
    # The core did not get it (the session ended): the future tells it.
    refused = ProxyRunningSession(
        tmp_path, lambda fn, keep=False: fn(), lambda c: False, lambda n, w: None
    ).submit_annotation_command(3, "shot", "a command")
    with pytest.raises(RuntimeError, match="session ended"):
        refused.result(1)
