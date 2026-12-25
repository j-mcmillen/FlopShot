"""The mode of the session and the reference data in the core (issue #140, design 10.3).

The values are made for the tests. They are not from a device.
"""

from __future__ import annotations

import dataclasses
import json
from concurrent.futures import Future
from pathlib import Path
from typing import Any

import pytest
from core_rig import Rig

from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core import referencing
from flopshot.core.config import CoreConfig
from flopshot.core.core import Core, finish_session
from flopshot.output.integration import OpenGolfSimConfig, OpenGolfSimSnapshot
from flopshot.storage import reference as ref
from flopshot.storage.reference import MEASURED, Device, ReferenceSettings, ReferenceValue
from flopshot.storage.session import Session
from flopshot.storage.writer import StorageWriter, WriteResult

UTC = "2026-12-27T15:04:05.000000Z"


def speed(value: float) -> dict[str, ReferenceValue]:
    return {"ball_speed": ReferenceValue(value, "mph", MEASURED)}


def frames(rig: Rig, t: float) -> None:
    rig.frame("a", t + 0.035)
    rig.frame("b", t + 0.035)


def shoot(rig: Rig, number: int = 1, *, write: bool = True) -> Path:
    """One complete shot record (the lines of the simulated controller and two frames)."""
    t = 5.0 * number
    frames(rig, t)
    rig.feed(rig.lines(number, t), at_s=t + 0.2)
    if write:
        rig.written()
    return rig.session.records_dir / f"{number:04d}_shot"


def stored(folder: Path) -> ref.Reference:
    return ref.read_reference(folder).reference


def ball_speed(reference: ref.Reference | None) -> Any:
    assert reference is not None
    value = reference.state.values.get("ball_speed")
    return None if value is None else value.value


def changes(rig: Rig) -> list[out.ReferenceChanged]:
    return rig.of(out.ReferenceChanged)


def disk_full(*_args: Any) -> None:
    raise OSError("full")


@pytest.fixture
def rig(tmp_path: Path) -> Rig:
    rig = Rig(tmp_path, config=CoreConfig(end_grace_s=0.0))
    rig.ready()
    return rig


# ---------------------------------------------------------------- EnterReference


def test_the_values_go_to_the_last_record_with_the_settings_of_the_session(rig: Rig) -> None:
    folder = shoot(rig)
    settings = ReferenceSettings(device=Device("Rapsodo MLM2PRO", "SN1"), ball="rpt")
    rig.core.handle(cmd.SetReferenceSettings(settings))
    rig.core.handle(cmd.EnterReference(speed(100.0), request=7))
    first = changes(rig)[-1]
    assert (first.number, first.request, first.ok, first.queued) == (1, 7, True, True)
    assert ball_speed(first.reference) == 100.0
    rig.written()
    last = changes(rig)[-1]
    assert (last.request, last.ok, last.queued, last.has_data) == (7, True, False, True)
    reference = stored(folder)
    assert ball_speed(reference) == 100.0
    state = reference.state
    assert state.source == "manual" and state.ball == "rpt" and state.device.serial == "SN1"
    assert [h.source for h in reference.history] == ["manual"]


def test_no_reading_and_a_missed_shot_record(rig: Rig) -> None:
    rig.core.handle(cmd.MissedShot())
    rig.core.handle(cmd.EnterReference(None))
    assert changes(rig)[-1].queued and changes(rig)[-1].kind == "missed"
    rig.core.dumps.finish("test")
    rig.written()
    folder = rig.session.records_dir / "0001_missed"
    assert stored(folder).state.reading == ref.NO_READING
    count = rig.of(out.ReferenceCount)[-1]
    assert (count.with_data, count.records) == (1, 1)


def test_a_record_that_waits_for_its_frames_keeps_the_entries_in_order(rig: Rig) -> None:
    rig.feed(rig.lines(1, 5.0), at_s=5.2)  # no frame yet
    rig.core.handle(cmd.EnterReference(speed(100.0), 1))
    rig.core.handle(cmd.EnterReference(speed(101.0), 2))
    rig.core.handle(cmd.UndoReference(3))
    assert not [n for n in rig.writer.task_names if n.startswith("reference.json")]
    assert [(c.request, c.queued) for c in changes(rig)] == [(1, True), (2, True), (3, True)]
    frames(rig, 5.0)
    rig.at(9.0)
    rig.written()
    reference = stored(rig.session.records_dir / "0001_shot")
    assert ball_speed(reference) == 100.0 and len(reference.history) == 3
    assert [(c.request, c.queued, c.ok) for c in changes(rig)[3:]] == [
        (1, False, True),
        (2, False, True),
        (3, False, True),
    ]


def test_two_quick_changes_have_no_conflict_and_undo_and_redo(rig: Rig) -> None:
    folder = shoot(rig)
    rig.core.handle(cmd.EnterReference(speed(100.0)))
    rig.core.handle(cmd.EnterReference(speed(101.0)))  # before the first write
    rig.core.handle(cmd.UndoReference())
    rig.written()
    assert ball_speed(stored(folder)) == 100.0 and len(stored(folder).history) == 3
    assert all(c.ok for c in changes(rig))
    rig.core.handle(cmd.UndoReference())
    rig.written()
    assert ball_speed(stored(folder)) == 101.0


def test_undo_applies_to_the_record_of_the_last_change_not_to_the_last_record(rig: Rig) -> None:
    first = shoot(rig)
    rig.core.handle(cmd.EnterReference(speed(100.0)))
    second = shoot(rig, 2)
    rig.core.handle(cmd.UndoReference(9))
    rig.written()
    assert changes(rig)[-1].number == 1 and changes(rig)[-1].request == 9
    assert stored(first).state.reading == ref.NONE and not (second / "reference.json").exists()
    assert rig.of(out.ReferenceCount)[-1].with_data == 0
    # The label undo does not change the reference data.
    history = stored(first).history
    rig.core.handle(cmd.UndoLabel())
    rig.written()
    assert stored(first).history == history


def refused(rig: Rig, text: str) -> None:
    """The last change was refused with this text."""
    assert not changes(rig)[-1].ok and text in changes(rig)[-1].text


def test_undo_after_an_entry_without_a_change(rig: Rig) -> None:
    """The entry that changed nothing is not the last change (review R1)."""
    first, second = shoot(rig), shoot(rig, 2)
    rig.core.handle(cmd.EnterReference(speed(100.0), number=1))
    rig.core.handle(cmd.EnterReference(speed(110.0), number=2))
    rig.written()
    rig.core.handle(cmd.EnterReference(speed(100.0), number=1))
    rig.core.handle(cmd.UndoReference())
    rig.written()
    assert ball_speed(stored(first)) == 100.0 and stored(second).state.reading == ref.NONE
    rig.core.handle(cmd.UndoReference())  # the redo
    rig.written()
    assert ball_speed(stored(first)) == 100.0 and ball_speed(stored(second)) == 110.0


def test_undo_after_a_failed_write_changes_nothing(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    first, second = shoot(rig), shoot(rig, 2)
    rig.core.handle(cmd.EnterReference(speed(100.0), number=1))
    rig.written()
    for number in (1, 2):  # the same record, and a different record
        with monkeypatch.context() as patch:
            patch.setattr(ref, "write_json_atomic", disk_full)
            rig.core.handle(cmd.EnterReference(speed(101.0), number=number))
            rig.written()
        rig.core.handle(cmd.UndoReference())
        rig.written()
        refused(rig, f"(record {number}) was not written")
    assert ball_speed(stored(first)) == 100.0 and len(stored(first).history) == 1
    assert not (second / "reference.json").exists()


def test_an_undo_that_was_not_written_can_be_done_again(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = shoot(rig)
    rig.core.handle(cmd.EnterReference(speed(100.0)))
    rig.core.handle(cmd.EnterReference(speed(101.0)))
    rig.written()
    with monkeypatch.context() as patch:
        patch.setattr(ref, "write_json_atomic", disk_full)
        rig.core.handle(cmd.UndoReference())
        rig.core.handle(cmd.UndoReference())
        rig.written()
    assert ball_speed(stored(folder)) == 101.0
    for value in (100.0, 101.0):  # the undo, then the redo
        rig.core.handle(cmd.UndoReference())
        rig.written()
        assert ball_speed(stored(folder)) == value


@pytest.mark.parametrize("known", [True, False])
def test_undo_does_not_undo_a_change_of_the_shot_browser(
    rig: Rig, known: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``known`` False: the core does not know the content of the file (a write failed)."""
    folder = shoot(rig)
    rig.core.handle(cmd.EnterReference(speed(100.0)))
    rig.written()
    rig.core.handle(edit(rig, browser_values(stored(folder), 120.0)))
    rig.written()
    if not known:
        with monkeypatch.context() as patch:
            patch.setattr(ref, "write_json_atomic", disk_full)
            rig.core.handle(edit(rig, browser_values(stored(folder), 130.0)))
            rig.written()
    rig.core.handle(cmd.UndoReference())
    rig.written()
    refused(rig, "for example in the shot browser")
    assert ball_speed(stored(folder)) == 120.0 and len(stored(folder).history) == 2


def test_undo_only_for_the_record_that_the_panel_shows(rig: Rig) -> None:
    first, _ = shoot(rig), shoot(rig, 2)
    rig.core.handle(cmd.EnterReference(speed(100.0), number=1))
    rig.core.handle(cmd.UndoReference(3, number=2))
    refused(rig, "is of record 1")
    rig.core.handle(cmd.UndoReference(4, number=1))
    rig.written()
    assert stored(first).state.reading == ref.NONE


def test_undo_of_two_records(rig: Rig) -> None:
    """Only the last change: a second undo is the redo, not the undo of the change before."""
    first, second = shoot(rig), shoot(rig, 2)
    rig.core.handle(cmd.EnterReference(speed(100.0), number=1))
    rig.core.handle(cmd.EnterReference(speed(110.0), number=2))
    rig.core.handle(cmd.UndoReference())
    rig.written()
    assert ball_speed(stored(first)) == 100.0 and stored(second).state.reading == ref.NONE
    rig.core.handle(cmd.UndoReference())
    rig.written()
    assert ball_speed(stored(first)) == 100.0 and ball_speed(stored(second)) == 110.0


def test_undo_when_the_state_was_not_known(rig: Rig, monkeypatch: pytest.MonkeyPatch) -> None:
    """The changes after a failed write read the file first: their undo operates too."""
    folder = shoot(rig)
    with monkeypatch.context() as patch:
        patch.setattr(ref, "write_json_atomic", disk_full)
        rig.core.handle(cmd.EnterReference(speed(99.0)))
        rig.written()
    rig.core.handle(cmd.EnterReference(speed(100.0)))
    rig.core.handle(cmd.EnterReference(speed(100.0), 7))  # changes nothing
    rig.core.handle(cmd.UndoReference(8))
    rig.written()
    refused(rig, "changed nothing")
    rig.core.handle(cmd.UndoReference())
    rig.written()
    assert stored(folder).state.reading == ref.NONE


def fail_first(monkeypatch: pytest.MonkeyPatch) -> None:
    """Only the first write fails."""
    real, calls = ref.write_json_atomic, []

    def write(*args: Any, **kwargs: Any) -> Any:
        calls.append(args)
        if len(calls) == 1:
            raise OSError("full")
        return real(*args, **kwargs)

    monkeypatch.setattr(ref, "write_json_atomic", write)


def test_the_entries_after_a_failed_write_have_the_correct_reason(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review R10: one warning, and a later entry is written."""
    folder = shoot(rig)
    fail_first(monkeypatch)
    for n in (1, 2, 3):
        rig.core.handle(cmd.EnterReference(speed(100.0 + n), n))
    rig.written()
    assert rig.messages("warning") == [
        "The reference data of record 1 was not written: full. The 2 changes after it were not "
        "written either."
    ]
    failed = [c for c in changes(rig) if not c.queued]
    assert [(c.request, c.ok) for c in failed] == [(1, False), (2, False), (3, False)]
    assert all("full" in c.text for c in failed)
    assert rig.of(out.ReferenceCount)[-1].with_data == 0
    rig.core.handle(cmd.EnterReference(speed(104.0), 4))
    rig.core.handle(cmd.EnterReference(speed(105.0), 5))
    rig.written()
    assert ball_speed(stored(folder)) == 105.0 and len(stored(folder).history) == 2
    assert len(rig.messages("warning")) == 1


def test_one_warning_at_the_session_end_for_the_entries_after_a_failed_write(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    shoot(rig)
    for n in (1, 2):
        rig.core.put(cmd.EnterReference(speed(100.0 + n), n))
    rig.core.end_session()
    fail_first(monkeypatch)
    rig.writer.flush()
    assert rig.core.reference.unwritten() == [
        "The reference data of record 1 was not written: full. The change after it was not "
        "written either."
    ]


def test_the_same_values_again_are_no_change(rig: Rig) -> None:
    folder = shoot(rig)
    rig.core.handle(cmd.EnterReference(speed(100.0)))
    rig.written()
    count = len(changes(rig))
    rig.core.handle(cmd.EnterReference(speed(100.0), 5))
    rig.written()
    assert len(changes(rig)) == count + 1  # one event: nothing was written
    assert changes(rig)[-1].ok and not changes(rig)[-1].queued and changes(rig)[-1].request == 5
    assert len(stored(folder).history) == 1


def test_a_number_gives_the_record_that_the_panel_showed(rig: Rig) -> None:
    first, second = shoot(rig), shoot(rig, 2)
    rig.core.handle(cmd.EnterReference(speed(100.0), number=1))  # record 2 is the last
    rig.written()
    assert ball_speed(stored(first)) == 100.0 and not (second / "reference.json").exists()
    rig.core.handle(cmd.EnterReference(speed(100.0), 4, number=77))
    assert not changes(rig)[-1].ok and changes(rig)[-1].request == 4
    assert "77 is not a recent record" in rig.messages("warning")[-1]


def test_refusals(rig: Rig) -> None:
    rig.core.handle(cmd.EnterReference(speed(100.0), 1))
    assert rig.messages("warning")[-1] == referencing.NO_RECORD_TEXT
    rig.core.handle(cmd.UndoReference(2))
    assert "no change" in rig.messages("warning")[-1]
    folder = shoot(rig)
    bad = {"ball_speed": ReferenceValue(-1.0, "mph", MEASURED)}
    rig.core.handle(cmd.EnterReference(bad, 3))
    rig.core.handle(cmd.EnterReference({}, 4))
    rig.core.handle(cmd.EnterReference({"ball_speed": 12.0}, 5))  # type: ignore[dict-item]
    rig.core.handle(cmd.SetMode("opengolfsim"))
    rig.core.handle(cmd.EnterReference(speed(100.0), 6))
    assert rig.messages("warning")[-1] == referencing.CAPTURE_ONLY_TEXT
    rig.written()
    assert [(c.request, c.ok) for c in changes(rig)] == [(n, False) for n in range(1, 7)]
    assert not (folder / "reference.json").exists()
    assert rig.messages("error") == []


def test_a_failed_write_is_told_and_the_next_change_reads_the_file(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = shoot(rig)
    rig.core.handle(cmd.EnterReference(speed(100.0)))
    rig.written()
    with monkeypatch.context() as patch:
        patch.setattr(ref, "write_json_atomic", disk_full)
        rig.core.handle(cmd.EnterReference(speed(101.0), 8))
        rig.written()
    assert not changes(rig)[-1].ok and changes(rig)[-1].request == 8
    assert rig.messages("warning")[-1] == "The reference data of record 1 was not written: full."
    assert not rig.of(out.LabelsNotWritten)  # the labels have no part in it
    assert ball_speed(stored(folder)) == 100.0
    # The file changed in the meantime: the next change starts from the file.
    ref.write_command(folder, ref.clear(stored(folder), utc=UTC, history_source="browser"))
    rig.core.handle(cmd.EnterReference(speed(102.0), 9))
    rig.core.handle(cmd.EnterReference(speed(103.0), 10))  # before the result
    rig.written()
    assert [c.ok for c in changes(rig)[-4:]] == [True] * 4
    reference = stored(folder)
    assert ball_speed(reference) == 103.0 and len(reference.history) == 4
    rig.core.handle(cmd.UndoReference())  # the state is known again
    rig.written()
    assert ball_speed(stored(folder)) == 102.0


def test_a_record_that_is_never_written_gives_a_warning(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig.feed(rig.lines(1, 5.0), at_s=5.2)
    rig.core.handle(cmd.EnterReference(speed(100.0), 3))
    monkeypatch.setattr(rig.writer, "submit", disk_full)
    frames(rig, 5.0)
    rig.at(9.0)
    failed = [c for c in changes(rig) if c.request == 3][-1]
    assert not failed.ok
    count = rig.of(out.ReferenceCount)[-1]
    assert (count.with_data, count.records) == (0, 1)
    assert any("The reference data of record 1 was not" in m for m in rig.messages("warning"))
    rig.core.handle(cmd.EnterReference(speed(100.0), 4))
    assert "was not written: it cannot have reference data" in rig.messages("warning")[-1]


def test_a_record_whose_write_failed_is_not_in_the_count(rig: Rig) -> None:
    shoot(rig, 1)
    shoot(rig, 2)
    assert rig.of(out.ReferenceCount)[-1].records == 2
    rig.core.handle(WriteResult("shot", 2, False, None, "the disk is full (test)", 0.1))
    assert rig.of(out.ReferenceCount)[-1].records == 1


def drain(rig: Rig) -> None:
    while not rig.core.inbox.empty():
        rig.core.handle(rig.core.inbox.get_nowait())
        rig.run_jobs()


def test_a_record_whose_rename_waits(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Windows can refuse the rename of the record folder: the change waits for it."""
    from flopshot.storage import writer as writer_module

    rig = Rig(tmp_path, config=CoreConfig(end_grace_s=0.0))
    writer = StorageWriter(rig.session.folder, rig.session.events, on_result=rig.core.put)
    rig.core._writer = writer
    real = writer_module.rename_with_retry
    refused = [True]

    def rename(src: Path, dst: Path, **kwargs: Any) -> None:
        if refused[0]:
            raise PermissionError("in use")
        real(src, dst, **kwargs)

    monkeypatch.setattr(writer_module, "rename_with_retry", rename)
    writer.start()
    rig.ready()
    shoot(rig, write=False)
    rig.core.handle(cmd.EnterReference(speed(100.0), 1))
    assert writer.wait_idle(10.0)
    drain(rig)
    assert [(c.queued, c.ok) for c in changes(rig)] == [(True, True)]
    refused[0] = False
    rig.core.handle(cmd.EnterReference(speed(101.0), 2))
    assert writer.wait_idle(10.0)
    drain(rig)
    assert [(c.request, c.queued, c.ok) for c in changes(rig)[-2:]] == [
        (1, False, True),
        (2, False, True),
    ]
    assert ball_speed(stored(rig.session.records_dir / "0001_shot")) == 101.0
    assert writer.close(10.0)


# ---------------------------------------------------------------- the shot browser


def edit(rig: Rig, command: Any, number: int = 1, **values: Any) -> cmd.EditRecordReference:
    folder = values.pop("folder", rig.session.folder)
    return cmd.EditRecordReference(number, values.pop("kind", "shot"), command, Future(), folder)


def browser_values(base: ref.Reference, value: float) -> ref.Command:
    return ref.set_values(
        base,
        speed(value),
        utc=UTC,
        source="manual",
        device=Device(),
        ball=None,
        history_source="browser",
    )


def test_the_shot_browser_changes_a_record_of_the_running_session(rig: Rig) -> None:
    folder = shoot(rig)
    c = edit(rig, browser_values(ref.EMPTY, 100.0))
    rig.core.handle(c)
    rig.written()
    assert c.done.result(0) == stored(folder)
    assert changes(rig)[-1].request == 0 and changes(rig)[-1].ok
    assert rig.of(out.ReferenceCount)[-1].with_data == 1
    # The panel continues from the change of the browser.
    rig.core.handle(cmd.EnterReference(speed(101.0)))
    rig.written()
    assert [h.source for h in stored(folder).history] == ["browser", "manual"]
    # A browser that did not see the last change: a conflict, and the core keeps its state.
    stale = edit(rig, browser_values(ref.EMPTY, 99.0))
    rig.core.handle(stale)
    rig.core.handle(cmd.EnterReference(speed(102.0)))
    rig.written()
    assert isinstance(stale.done.exception(0), ref.ConflictError)
    assert ball_speed(stored(folder)) == 102.0
    # The edit operates in OpenGolfSim mode too.
    rig.core.handle(cmd.SetMode("opengolfsim"))
    c = edit(rig, browser_values(stored(folder), 50.0))
    rig.core.handle(c)
    rig.written()
    assert ball_speed(c.done.result(0)) == 50.0


def test_a_bad_change_of_the_browser_gives_the_reason(rig: Rig, tmp_path: Path) -> None:
    shoot(rig)
    good = browser_values(ref.EMPTY, 100.0)
    for c, text in (
        (edit(rig, good, folder=tmp_path / "other"), "not for the running session"),
        (edit(rig, good, folder=None), "not for the running session"),
        (edit(rig, good, kind="missed"), "is a shot record"),
        (edit(rig, "text"), "bad change"),
    ):
        rig.core.handle(c)
        assert text in str(c.done.exception(0))
    rig.written()
    assert not (rig.session.records_dir / "0001_shot" / "reference.json").exists()


# ---------------------------------------------------------------- the count, a session opened again


def reopened(rig: Rig, **core_options: Any) -> tuple[Core, list[Any]]:
    finish_session(rig.writer, rig.session)
    session = rig.session = Session.open(rig.session.folder)
    events: list[Any] = []
    writer = type(rig.writer)(session)
    core = Core(
        session=session,
        clock=rig.clock,
        link=None,
        frames=rig.frames,
        writer=writer,
        listeners=[events.append],
        disk_jobs=rig.disk_jobs,
        **core_options,
    )
    core.reference.publish()
    for result in writer.flush():
        core.handle(result)
    return core, events


def test_the_count_also_after_the_app_opens_the_session_again(rig: Rig) -> None:
    for n in (1, 2, 3):
        shoot(rig, n)
    rig.core.handle(cmd.EnterReference(speed(100.0)))
    rig.core.handle(cmd.EnterReference(None, number=1))
    rig.written()
    count = rig.of(out.ReferenceCount)[-1]
    assert (count.with_data, count.records) == (2, 3)
    settings = ReferenceSettings(ball="rpt", auto_open=True)
    rig.core.handle(cmd.SetReferenceSettings(settings))
    rig.written()
    # A damaged file: the record does not count, and the user gets a warning.
    (rig.session.records_dir / "0002_shot" / "reference.json").write_text("{", "utf-8")
    core, events = reopened(rig)
    count = [e for e in events if isinstance(e, out.ReferenceCount)][-1]
    assert (count.with_data, count.records) == (2, 3)
    assert any("record 2" in e.text for e in events if isinstance(e, out.Message))
    assert core.reference.settings.auto_open and core.reference.settings.ball == "rpt"
    # This core did not get the records of the earlier part (``Core(earlier=...)``, as the app
    # gives them: test_core_continue_reference.py): it knows no last record.
    core.handle(cmd.EnterReference(None))
    assert events[-1].text == referencing.NO_RECORD_TEXT


# ---------------------------------------------------------------- the session end


def test_an_entry_in_the_queue_at_the_session_end_is_written(rig: Rig) -> None:
    rig.feed(rig.lines(1, 5.0), at_s=5.2)  # the record is open: the end completes it
    rig.core.handle(cmd.EnterReference(speed(100.0), 1))
    stale = edit(rig, browser_values(ref.EMPTY, 90.0))
    rig.core.put(cmd.EnterReference(speed(101.0), 2))
    rig.core.put(stale)
    rig.core.end_session()
    finish_session(rig.writer, rig.session)
    folder = rig.session.records_dir / "0001_shot"
    assert ball_speed(stored(folder)) == 101.0 and len(stored(folder).history) == 2
    assert isinstance(stale.done.exception(0), ref.ConflictError)
    assert len(rig.core.reference.unwritten()) == 1  # the app tells it at the end


def test_a_change_of_the_mode_in_the_queue_at_the_session_end_is_written(rig: Rig) -> None:
    rig.core.put(cmd.SetMode("opengolfsim"))
    rig.core.end_session()
    finish_session(rig.writer, rig.session)
    assert session_settings(rig)["mode"] == "opengolfsim"


def test_an_entry_that_waits_for_a_record_at_the_end_is_told(rig: Rig) -> None:
    rig.feed(rig.lines(1, 5.0), at_s=5.2)  # the record waits for its frames
    rig.core.handle(cmd.EnterReference(speed(100.0), 1))
    rig.core.reference.end()  # the last step of the session end, and the record did not go out
    assert rig.messages("warning")[-1] == (
        "The reference data of record 1 was not written: the record was not written: the session "
        "ended."
    )
    assert changes(rig)[-1].request == 1 and not changes(rig)[-1].ok


def test_a_change_after_the_session_end_is_refused(rig: Rig) -> None:
    shoot(rig)
    rig.core.end_session()
    c = edit(rig, browser_values(ref.EMPTY, 90.0))
    rig.core.put(cmd.EnterReference(speed(101.0), 2))
    rig.core.put(c)
    assert str(c.done.exception(0)) == referencing.ENDED_TEXT
    assert changes(rig)[-1].request == 2 and not changes(rig)[-1].ok
    assert rig.messages("warning")[-1] == referencing.ENDED_TEXT


def test_unwritten_names_a_write_that_failed_after_the_end(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    shoot(rig)
    rig.core.put(cmd.EnterReference(speed(101.0), 2))
    rig.core.end_session()
    with monkeypatch.context() as patch:
        patch.setattr(ref, "write_json_atomic", disk_full)
        rig.writer.flush()
    assert rig.core.reference.unwritten() == [
        "The reference data of record 1 was not written: full."
    ]


# ---------------------------------------------------------------- the mode


def session_settings(rig: Rig) -> dict[str, Any]:
    return json.loads((rig.session.folder / "session.json").read_text("utf-8"))["settings"]


def test_the_mode_goes_to_session_json_and_to_the_events(rig: Rig) -> None:
    assert rig.core.reference.mode == "capture"  # a session without the field
    rig.core.handle(cmd.SetArmTime(120))
    rig.core.handle(cmd.SetMode("opengolfsim"))
    rig.core.handle(cmd.SetReferenceSettings(ReferenceSettings(ball="rpt")))
    rig.written()
    settings = session_settings(rig)
    assert settings["mode"] == "opengolfsim" and settings["arm_time_s"] == 120
    assert settings["reference"]["ball"] == "rpt"
    lines = [e for e in rig.jsonl() if e["type"] == "settings" and e["target"] == "app"]
    assert [(e["name"], e["old"], e["new"]) for e in lines] == [("mode", "capture", "opengolfsim")]
    assert [e.mode for e in rig.of(out.ModeChanged)] == ["opengolfsim"]
    rig.core.handle(cmd.SetMode("opengolfsim"))  # no change
    rig.core.handle(cmd.SetMode("range"))
    assert "unknown mode" in rig.messages("warning")[-1]
    assert len(rig.of(out.ModeChanged)) == 1
    core, events = reopened(rig)
    assert core.reference.mode == "opengolfsim"
    assert [e.mode for e in events if isinstance(e, out.ModeChanged)] == ["opengolfsim"]


def test_a_bad_mode_in_the_file_gives_capture_mode_and_a_warning(rig: Rig) -> None:
    rig.session.update(extra={"settings": {"mode": "range", "reference": {"ball": 3}}})
    core, events = reopened(rig)
    assert core.reference.mode == "capture"
    texts = [e.text for e in events if isinstance(e, out.Message)]
    assert any("mode 'range' is not known" in t for t in texts)
    assert any("reference.ball is not a text" in t for t in texts)


def test_bad_reference_settings_are_refused(rig: Rig) -> None:
    before = rig.core.reference.settings
    rig.core.handle(cmd.SetReferenceSettings(ReferenceSettings(behind_ball_m=-1.0)))
    rig.core.handle(cmd.SetReferenceSettings("text"))  # type: ignore[arg-type]
    assert rig.core.reference.settings is before
    assert not rig.of(out.ReferenceSettingsChanged)
    assert len(rig.messages("warning")) == 2


def test_settings_with_stored_content_of_a_later_version_can_change(rig: Rig) -> None:
    stored, problems = ref.reference_settings_from_json(
        {"units": {"speed": "knots"}, "fields": ["carry", "grip"], "later": 1}
    )
    assert problems
    rig.core.handle(cmd.SetReferenceSettings(dataclasses.replace(stored, auto_open=True)))
    rig.written()
    data = session_settings(rig)["reference"]
    assert data["units"]["speed"] == "knots" and data["fields"] == ["carry", "grip"]
    assert data["auto_open"] is True and data["later"] == 1
    assert rig.messages("warning") == []


class FakeBridge:
    """The OpenGolfSim output: no socket."""

    def __init__(self, config: OpenGolfSimConfig) -> None:
        self.config = config
        self.configs: list[OpenGolfSimConfig] = []
        self.sent: list[int] = []

    def configure(self, config: OpenGolfSimConfig) -> None:
        self.config = config
        self.configs.append(config)

    def set_device_status(self, _decision: object) -> None: ...

    def set_labels(self, _number: int, _labels: object) -> None: ...

    def snapshot(self) -> OpenGolfSimSnapshot:
        return OpenGolfSimSnapshot(self.config.enabled, False, "h", 1, "off", "")

    def __call__(self, _record: object) -> None: ...

    def on_analysis_written(self, record: Any, _folder: Path) -> None:
        if self.config.enabled:
            self.sent.append(record.number)


ON = OpenGolfSimConfig(enabled=True, host="127.0.0.1", port=1)
OFF = OpenGolfSimConfig(enabled=False, host="127.0.0.1", port=1)


def test_the_output_is_off_in_capture_mode(rig: Rig) -> None:
    rig.core.handle(cmd.SetOpenGolfSim(ON))
    assert rig.messages("warning")[-1] == referencing.OUTPUT_OFF_TEXT
    assert rig.core.opengolfsim is None  # no output was made
    bridge = FakeBridge(OFF)
    rig.core.opengolfsim = bridge  # type: ignore[assignment]
    rig.core.handle(cmd.SetOpenGolfSim(ON))
    assert bridge.configs == []
    rig.core.handle(cmd.SetOpenGolfSim(OFF))  # the output off is always permitted
    assert bridge.configs == [OFF]
    rig.core.handle(cmd.SetMode("opengolfsim"))
    assert bridge.config.enabled is False  # the change of the mode does not start the output
    rig.core.handle(cmd.SetOpenGolfSim(ON))
    assert bridge.config.enabled is True
    rig.core.handle(cmd.SetMode("capture"))
    assert bridge.config.enabled is False


def test_a_shot_of_capture_mode_does_not_go_out_after_the_change(rig: Rig) -> None:
    bridge = FakeBridge(OFF)
    rig.core.opengolfsim = bridge  # type: ignore[assignment]
    shoot(rig, write=False)
    rig.core.handle(cmd.SetMode("opengolfsim"))
    rig.core.handle(cmd.SetOpenGolfSim(ON))
    rig.written()
    assert bridge.sent == []
    shoot(rig, 2)
    assert bridge.sent == [2]


def test_a_core_in_capture_mode_does_not_start_an_output_that_is_on(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A session that the app opens again uses the mode of its file (also with the option
    ``--opengolfsim``)."""
    made: list[OpenGolfSimConfig] = []

    def make(_self: Core, config: OpenGolfSimConfig) -> FakeBridge:
        made.append(config)
        return FakeBridge(config)

    monkeypatch.setattr(Core, "_make_opengolfsim", make)
    core, _ = reopened(rig, opengolfsim=ON)
    assert made[-1].enabled is False and core._ogs_refused_at_start
    rig.session.update(extra={"settings": {"mode": "opengolfsim"}})
    core, _ = reopened(rig, opengolfsim=ON)
    assert made[-1].enabled is True and not core._ogs_refused_at_start


# ---------------------------------------------------------------- safety


def test_the_new_commands_send_nothing_to_the_controller(rig: Rig) -> None:
    shoot(rig)
    rig.run_jobs()
    before = list(rig.link.commands)
    arm = len(rig.of(out.ArmState))
    for command in (
        cmd.SetMode("opengolfsim"),
        cmd.SetMode("capture"),
        cmd.SetReferenceSettings(ReferenceSettings()),
        cmd.EnterReference(speed(100.0)),
        cmd.EnterReference(None),
        cmd.UndoReference(),
        edit(rig, browser_values(ref.EMPTY, 90.0)),
    ):
        rig.core.handle(command)
        rig.run_jobs()
        rig.written()
    assert rig.link.commands == before and len(rig.of(out.ArmState)) == arm


# ---------------------------------------------------------------- CaptureApp and the runner


def test_the_app_tells_the_entries_that_were_not_written_after_the_end(
    tmp_path: Path, sim_setup: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from integration_rig import start_app

    app, _ = start_app(tmp_path, sim_setup)
    assert app.core is not None
    monkeypatch.setattr(app.core.reference, "unwritten", lambda: ["record 1 (test)"])
    app.end()
    assert "record 1 (test)" in app.end_errors


def test_the_app_writes_the_mode_and_the_settings_at_the_start(tmp_path: Path) -> None:
    from flopshot.core.app import SessionParams

    def written(params: SessionParams) -> dict[str, Any]:
        session = Session.create(tmp_path, params.name, extra=params.session_extra())
        session.close()
        return json.loads((session.folder / "session.json").read_text("utf-8"))

    assert written(SessionParams("a"))["settings"] == {"mode": "capture"}
    params = SessionParams(
        "b",
        extra={"synthetic": {"seed": 1}, "settings": {"arm_time_s": 60}},
        mode="opengolfsim",
        reference=ReferenceSettings(ball="rpt"),
    )
    data = written(params)
    assert data["synthetic"] == {"seed": 1}
    assert data["settings"]["mode"] == "opengolfsim" and data["settings"]["arm_time_s"] == 60
    assert data["settings"]["reference"]["ball"] == "rpt"
    with pytest.raises(ValueError, match="bad mode"):
        SessionParams("c", mode="range").session_extra()
