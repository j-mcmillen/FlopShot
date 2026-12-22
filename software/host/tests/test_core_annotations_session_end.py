"""A change of the image labels at the session end (issue #339).

A command that comes during the session end is written: the storage writer is open until
``finish_session``. A command that comes after the end fails at once with a clear text. No
command waits for a result that cannot come.
"""

from __future__ import annotations

from collections.abc import Iterator
from concurrent.futures import Future
from pathlib import Path
from typing import Any

import pytest
from core_rig import Rig
from test_live_analysis import APP, _build_from_example

from flopshot.core import commands as cmd
from flopshot.core.analysis import LiveAnalysis
from flopshot.core.config import CoreConfig
from flopshot.core.core import finish_session
from flopshot.dataset.annotation_edit import AnnotationEditor
from flopshot.storage import annotations as an
from flopshot.storage.annotations import Annotations, NewTag
from flopshot.storage.writer import StorageWriter

UTC = "2026-12-21T10:00:00.000000Z"


def _command() -> an.Command:
    return an.add_items(
        Annotations(),
        source="human",
        source_version=None,
        camera="a",
        frame=0,
        items=[NewTag("glare")],
        utc=UTC,
    )


def _edit(rig: Rig) -> cmd.EditRecordAnnotations:
    return cmd.EditRecordAnnotations(1, "shot", _command(), Future(), rig.session.folder)


def _record(rig: Rig) -> Path:
    return rig.session.records_dir / "0001_shot"


def _tags(rig: Rig) -> list[str | None]:
    return [item.tag for item in an.read_annotations(_record(rig)).annotations.items]


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[Rig]:
    """A core rig with the real storage writer and one shot record that is written."""
    rig = Rig(tmp_path, config=CoreConfig(end_grace_s=0.0))
    writer = StorageWriter(rig.session.folder, rig.session.events, on_result=rig.core.put)
    writer.start()
    rig.core._writer = writer
    rig.ready()
    rig.frame("a", 5.035)
    rig.frame("b", 5.035)
    rig.feed(rig.lines(1, 5.0), at_s=5.2)
    writer.wait_idle(10.0)
    assert _record(rig).is_dir()
    yield rig
    writer.close(10.0)


@pytest.mark.parametrize("live", [False, True])
def test_a_command_in_the_inbox_at_the_session_end_is_written(rig: Rig, live: bool) -> None:
    if live:
        _live(rig)
    edit = _edit(rig)
    rig.core.put(edit)
    rig.core.end_session()
    assert [item.tag for item in edit.done.result(10.0).items] == ["glare"]
    finish_session(rig.core._writer, rig.session)
    assert _tags(rig) == ["glare"]


def _live(rig: Rig) -> None:
    rig.core.analysis = LiveAnalysis(
        rig.session.folder,
        app=APP,
        session_id=rig.session.session_id,
        submit_write=rig.core._writer.submit_task,
        put=rig.core.put,
        detector_factory=lambda: None,
        analyse=lambda _s, d, _r: _build_from_example(int(d.name[:4])),
    )


def test_a_command_during_the_wait_for_the_live_analysis_is_written(rig: Rig) -> None:
    _live(rig)
    edit = _edit(rig)
    real_finish = rig.core._finish_live_analysis

    def finish(limit_s: float) -> None:
        rig.core.put(edit)
        real_finish(limit_s)

    rig.core._finish_live_analysis = finish  # type: ignore[method-assign]
    rig.core.end_session()
    assert [item.tag for item in edit.done.result(10.0).items] == ["glare"]


@pytest.mark.parametrize("runner", ["link_jobs", "disk_jobs"])
def test_a_command_during_the_last_steps_is_written(rig: Rig, runner: str) -> None:
    """The close of a job runner can take some seconds. The writer is open all this time."""
    edit = _edit(rig)
    jobs = getattr(rig, runner)
    real_close = jobs.close

    def close(timeout: float | None = None) -> None:
        rig.core.put(edit)
        real_close(timeout)

    jobs.close = close
    rig.core.end_session()
    assert [item.tag for item in edit.done.result(10.0).items] == ["glare"]


def test_a_command_after_the_session_end_fails_at_once(rig: Rig) -> None:
    rig.core.end_session()
    by_put, by_handle = _edit(rig), _edit(rig)
    rig.core.put(by_put)  # no thread reads the inbox now
    rig.core.handle(by_handle)
    for edit in (by_put, by_handle):
        assert edit.done.done()
        with pytest.raises(RuntimeError, match="The session ended"):
            edit.done.result(0)
    finish_session(rig.core._writer, rig.session)
    assert _tags(rig) == []


@pytest.mark.parametrize("fails", [False, True])
def test_a_command_just_before_the_core_ends_gets_its_answer(rig: Rig, fails: bool) -> None:
    """The command comes after the last read of the inbox and before ``ended``, also when a
    step of the session end fails."""
    edit = _edit(rig)
    real_end = rig.core._end_capture

    def end() -> None:
        real_end()
        rig.core.put(edit)
        if fails:
            raise OSError("a step failed (test)")

    rig.core._end_capture = end  # type: ignore[method-assign]
    if fails:
        with pytest.raises(OSError):
            rig.core.end_session()
    else:
        rig.core.end_session()
    assert edit.done.done()
    with pytest.raises(RuntimeError, match="The session ended"):
        edit.done.result(0)


def test_the_editor_tells_that_the_session_ended(rig: Rig) -> None:
    """``AnnotationEditor`` gives an error, not "sent to the running session"."""

    class Running:
        folder = rig.session.folder

        def submit_labels(self, number: int, kind: str, labels: Any) -> None: ...

        def submit_annotation_command(self, number: int, kind: str, command: Any) -> Future[Any]:
            done: Future[Any] = Future()
            rig.core.put(cmd.EditRecordAnnotations(number, kind, command, done, self.folder))
            return done

    rig.core.end_session()
    editor = AnnotationEditor(Running())
    editor.timeout_s = 0.5
    result = editor.submit(rig.session.folder, 1, "shot", _record(rig), _command())
    assert not result.ok and not result.submitted
    assert "record 1: The session ended. The image labels were not changed." in result.text
