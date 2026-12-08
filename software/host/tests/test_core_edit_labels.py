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
