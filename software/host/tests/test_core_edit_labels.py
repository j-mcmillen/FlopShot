"""EditRecordLabels: the shot browser changes the labels of a record of the running session
through the core (milestone 6 contract, the RULE of the I/O path)."""

from __future__ import annotations

import shutil
from pathlib import Path

from core_rig import Rig

from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.storage import labels as lab
from flopshot.storage.reader import read_labels

CAM = 31e-6
UTC = "2026-12-20T19:40:00.000000Z"


def shot(rig: Rig, shot_id: int, t: float) -> None:
    rig.frame("a", t + CAM + 0.03)
    rig.frame("b", t + CAM + 0.03)
    rig.feed(rig.lines(shot_id, t), at_s=t + 0.2)


def written_rig(tmp_path: Path, shots: int = 1) -> Rig:
    rig = Rig(tmp_path)
    rig.ready()
    for k in range(shots):
        shot(rig, k + 1, 5.0 + 2 * k)
    rig.written()
    return rig


def record_dir(rig: Rig, n: int) -> Path:
    return rig.session.records_dir / f"{n:04d}_shot"


def browser_edit(rig: Rig, n: int, field: str, value: object) -> cmd.EditRecordLabels:
    """As the editor of the browser: read labels.json, apply the change."""
    labels = read_labels(record_dir(rig, n))
    return cmd.EditRecordLabels(n, "shot", lab.set_field(labels, field, value, lab.BROWSER, UTC))


def test_edit_is_written_by_the_writer_and_undo_of_the_key_reverts_it(tmp_path: Path) -> None:
    rig = written_rig(tmp_path)
    rig.core.handle(browser_edit(rig, 1, "club", "DR"))
    changed = rig.of(out.LabelsChanged)[-1]
    assert (changed.number, changed.labels.club, changed.queued) == (1, "DR", False)
    assert "labels.json of record 1" in rig.writer.task_names
    rig.written()
    labels = read_labels(record_dir(rig, 1))
    assert labels.club == "DR" and labels.history[-1].source == "browser"
    # The label book of the core has the change: Ctrl+Z (last record) reverts it.
    rig.core.handle(cmd.UndoLabel())
    rig.written()
    labels = read_labels(record_dir(rig, 1))
    assert labels.club == "7i" and labels.history[-1].source == "key"


def test_stale_edit_is_refused(tmp_path: Path) -> None:
    rig = written_rig(tmp_path)
    edit = browser_edit(rig, 1, "note", "from the browser")  # read before the key F
    rig.core.handle(cmd.ToggleReport("false_trigger"))
    n_changed = len(rig.of(out.LabelsChanged))
    rig.core.handle(edit)
    assert len(rig.of(out.LabelsChanged)) == n_changed
    assert any("changed after the shot browser read them" in m for m in rig.messages("warning"))
    rig.written()
    labels = read_labels(record_dir(rig, 1))
    assert labels.false_trigger is True and labels.note == ""


def test_edit_while_the_record_is_written_follows_it(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    rig.ready()
    shot(rig, 1, 5.0)
    assert rig.core.labels.get(1).state == "writing"
    labels = rig.core.labels.get(1).labels  # as on the disk after the write
    edit = cmd.EditRecordLabels(1, "shot", lab.set_field(labels, "player", "Ann", "browser", UTC))
    rig.core.handle(edit)
    assert rig.of(out.LabelsChanged)[-1].queued is True
    rig.written()
    assert read_labels(record_dir(rig, 1)).player == "Ann"


def test_report_from_the_browser_changes_the_counts(tmp_path: Path) -> None:
    rig = written_rig(tmp_path, shots=2)
    assert rig.of(out.SessionCountsEvent)[-1].false_trigger_count == 0
    rig.core.handle(browser_edit(rig, 1, "reports.false_trigger", True))
    counts = rig.of(out.SessionCountsEvent)[-1]
    assert counts.false_trigger_count == 1 and counts.attempts == 1


def test_record_not_in_the_label_book(tmp_path: Path) -> None:
    """A record that the core does not know (an older record, or one of the run before a
    resume): the writer writes it; the counts of this run do not change."""
    rig = written_rig(tmp_path)
    shutil.copytree(record_dir(rig, 1), record_dir(rig, 99))
    n_counts = len(rig.of(out.SessionCountsEvent))
    rig.core.handle(browser_edit(rig, 99, "reports.false_trigger", True))
    assert rig.of(out.LabelsChanged)[-1].number == 99
    assert len(rig.of(out.SessionCountsEvent)) == n_counts
    rig.written()
    assert read_labels(record_dir(rig, 99)).false_trigger is True
    assert read_labels(record_dir(rig, 1)).false_trigger is False


def test_no_change_and_bad_edits(tmp_path: Path) -> None:
    rig = written_rig(tmp_path)
    same = read_labels(record_dir(rig, 1))
    n_changed = len(rig.of(out.LabelsChanged))
    rig.core.handle(cmd.EditRecordLabels(1, "shot", same))
    assert any("no change" in m for m in rig.messages("info"))
    rig.core.handle(cmd.EditRecordLabels(1, "missed", same))
    assert any("is a shot record, not missed" in m for m in rig.messages("warning"))
    rig.core.handle(cmd.EditRecordLabels(1, "other", same))
    assert any("bad label change" in m for m in rig.messages("warning"))
    assert len(rig.of(out.LabelsChanged)) == n_changed


def test_failed_record_is_refused(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    rig.ready()

    def refuse(item: object) -> None:
        raise RuntimeError("the storage writer is closed")

    rig.writer.submit = refuse  # type: ignore[method-assign]
    shot(rig, 1, 5.0)
    labels = rig.core.labels.get(1).labels
    rig.core.handle(
        cmd.EditRecordLabels(1, "shot", lab.set_field(labels, "club", "DR", "browser", UTC))
    )
    assert any("was not written; its labels cannot change" in m for m in rig.messages("warning"))


def test_edit_at_the_session_end_is_written(tmp_path: Path) -> None:
    rig = written_rig(tmp_path)
    rig.core.put(browser_edit(rig, 1, "note", "last change"))
    rig.core.end_session()
    rig.written()
    assert read_labels(record_dir(rig, 1)).note == "last change"


# ----- review of milestone 6 (dataset-verify fix 1): answers and records outside the book -----


class Running:
    """``RunningSession`` as the UI gives it: the core handles the command at once, but the
    storage writer has not run yet (it is busy with a shot). ``known_labels``: the labels of
    the last ``LabelsChanged`` of a record (the cache of the browser), if ``cache``."""

    def __init__(self, rig: Rig, cache: bool = False) -> None:
        self.rig = rig
        self.folder = rig.session.folder
        self.cache = cache
        self.request = 0

    def submit_labels(self, number: int, kind: str, labels: lab.Labels) -> None:
        self.request += 1
        fields = cmd.EditRecordLabels.__dataclass_fields__  # the request number (review fix)
        extra = (self.request,) if "request" in fields else ()
        self.rig.core.handle(cmd.EditRecordLabels(number, kind, labels, *extra))

    def known_labels(self, number: int) -> lab.Labels | None:
        if not self.cache:
            return None
        changed = [e for e in self.rig.of(out.LabelsChanged) if e.number == number]
        return changed[-1].labels if changed else None


def old_record(rig: Rig, n: int = 99) -> object:
    """A record that the label book does not know (older than 64 records), as the index
    gives it."""
    from flopshot.dataset.index import DataIndex

    shutil.copytree(record_dir(rig, 1), record_dir(rig, n))
    index = DataIndex(rig.session.folder.parent)
    return next(r for r in index.records([rig.session.folder]) if r.number == n)


def results(rig: Rig) -> list[out.LabelEditResult]:
    return rig.of(out.LabelEditResult)


def test_second_edit_outside_the_label_book_does_not_lose_the_first(tmp_path: Path) -> None:
    """data-write 1: club=DR, then player=Ann before the writer wrote the first change. The
    second change was built from the old labels.json: the core refuses it (before the fix it
    was accepted and the first change was lost)."""
    from flopshot.dataset.edit import Editor, LabelEdit
    from flopshot.dataset.index import DataIndex

    rig = written_rig(tmp_path)
    rec = old_record(rig)
    editor = Editor(DataIndex(rig.session.folder.parent), Running(rig))
    first = editor.apply([rec], LabelEdit("club", "DR"))
    second = editor.apply([rec], LabelEdit("player", "Ann"))  # the writer did not run yet
    assert first.submitted and second.submitted
    rig.written()
    labels = read_labels(record_dir(rig, 99))
    assert labels.club == "DR" and labels.player != "Ann"
    assert any(h.field == "club" and h.new == "DR" for h in labels.history)
    answers = results(rig)
    assert [(a.request, a.ok) for a in answers] == [(1, True), (2, False)]
    assert "Do it again" in answers[1].text


def test_undo_outside_the_label_book_does_not_undo_the_wrong_change(tmp_path: Path) -> None:
    from flopshot.dataset.edit import Editor, LabelEdit
    from flopshot.dataset.index import DataIndex

    rig = written_rig(tmp_path)
    rec = old_record(rig)
    editor = Editor(DataIndex(rig.session.folder.parent), Running(rig))
    editor.apply([rec], LabelEdit("note", "first"))
    rig.written()
    editor.apply([rec], LabelEdit("reports.bad_capture", True))  # not written yet
    editor.undo(rec)  # read from the disk: refused, it would undo the note
    rig.written()
    labels = read_labels(record_dir(rig, 99))
    assert labels.bad_capture is True and labels.note == "first"
    assert results(rig)[-1].ok is False


def test_bulk_then_bulk_on_old_records_keeps_both_with_the_browser_cache(tmp_path: Path) -> None:
    """The browser gives the labels of the last LabelsChanged (``known_labels``): a second
    bulk change before the writer wrote the first one continues it."""
    from flopshot.dataset.edit import Editor, LabelEdit
    from flopshot.dataset.index import DataIndex

    rig = written_rig(tmp_path)
    shutil.copytree(record_dir(rig, 1), record_dir(rig, 99))
    shutil.copytree(record_dir(rig, 1), record_dir(rig, 98))
    index = DataIndex(rig.session.folder.parent)
    recs = [r for r in index.records([rig.session.folder]) if r.number in (98, 99)]
    editor = Editor(index, Running(rig, cache=True))
    editor.apply(recs, LabelEdit("club", "DR"))
    editor.apply(recs, LabelEdit("player", "Ann"))  # the writer did not run yet
    assert [a.ok for a in results(rig)] == [True, True, True, True]
    rig.written()
    for n in (98, 99):
        labels = read_labels(record_dir(rig, n))
        assert (labels.club, labels.player) == ("DR", "Ann")


def test_each_edit_gets_exactly_one_answer(tmp_path: Path) -> None:
    rig = written_rig(tmp_path)
    same = read_labels(record_dir(rig, 1))
    new = lab.set_field(same, "club", "DR", lab.BROWSER, UTC)
    commands = [
        cmd.EditRecordLabels(1, "other", same, 1),  # bad kind
        cmd.EditRecordLabels(1, "missed", same, 2),  # wrong kind
        cmd.EditRecordLabels(1, "shot", same, 3),  # no change: ok
        cmd.EditRecordLabels(1, "shot", new, 4),  # accepted
        cmd.EditRecordLabels(1, "shot", lab.set_field(same, "ball", "radar", "browser", UTC), 5),
    ]
    for c in commands:
        rig.core.handle(c)
    answers = [(a.request, a.ok) for a in results(rig)]
    assert answers == [(1, False), (2, False), (3, True), (4, True), (5, False)]
    # The answer comes after LabelsChanged (the browser has the new labels then).
    kinds = [
        type(e).__name__
        for e in rig.events
        if type(e).__name__ in ("LabelsChanged", "LabelEditResult")
    ]
    assert kinds[-3:] == ["LabelsChanged", "LabelEditResult", "LabelEditResult"]


def test_answers_of_a_closed_writer_a_failed_record_and_the_session_end(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    rig.ready()

    def refuse(item: object) -> None:
        raise RuntimeError("the storage writer is closed")

    rig.writer.submit = refuse  # type: ignore[method-assign]
    shot(rig, 1, 5.0)
    labels = rig.core.labels.get(1).labels
    rig.core.handle(
        cmd.EditRecordLabels(1, "shot", lab.set_field(labels, "club", "DR", "browser", UTC), 7)
    )
    assert [(a.request, a.ok) for a in results(rig)] == [(7, False)]

    rig2 = written_rig(tmp_path / "b")
    rig2.writer.submit_labels = refuse  # type: ignore[method-assign]
    rig2.core.handle(browser_edit(rig2, 1, "note", "x"))
    assert results(rig2)[-1].ok is False and "not written" in results(rig2)[-1].text

    rig3 = written_rig(tmp_path / "c")
    edit = browser_edit(rig3, 1, "note", "last change")
    rig3.core.put(cmd.EditRecordLabels(edit.number, edit.kind, edit.labels, 9))
    rig3.core.end_session()
    assert [(a.request, a.ok) for a in results(rig3)] == [(9, True)]


def test_a_failed_labels_write_forgets_the_record_outside_the_book(tmp_path: Path) -> None:
    rig = written_rig(tmp_path)
    shutil.copytree(record_dir(rig, 1), record_dir(rig, 99))
    first = cmd.EditRecordLabels(99, "shot", browser_edit(rig, 99, "club", "DR").labels, 1)
    rig.core.handle(first)
    shutil.rmtree(record_dir(rig, 99))  # the write of labels.json fails
    rig.written()
    (failed,) = rig.of(out.LabelsNotWritten)
    assert (failed.number, failed.forgotten) == (99, True)
    assert 99 not in rig.core._browser_labels
    # The record comes back (as on the disk): a change built from the disk is accepted.
    shutil.copytree(record_dir(rig, 1), record_dir(rig, 99))
    rig.core.handle(
        cmd.EditRecordLabels(99, "shot", browser_edit(rig, 99, "ball", "radar").labels, 2)
    )
    assert results(rig)[-1].ok is True
