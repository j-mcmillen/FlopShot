"""Label changes of the shot browser (flopshot.dataset.edit)."""

from __future__ import annotations

from pathlib import Path

import pytest
from dataset_rig import add_missed, add_shot, make_session, snapshot

import flopshot.dataset.edit as edit_mod
from flopshot.dataset.edit import Editor, LabelEdit
from flopshot.dataset.index import DataIndex, RecordSummary
from flopshot.storage.labels import last_user_group
from flopshot.storage.lock import SessionLock
from flopshot.storage.model import Labels
from flopshot.storage.reader import read_labels


class FakeRunning:
    """The running session as the UI gives it (app.command(EditRecordLabels(...)))."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.sent: list[tuple[int, str, Labels]] = []

    def submit_labels(self, number: int, kind: str, labels: Labels) -> None:
        self.sent.append((number, kind, labels))


@pytest.fixture
def two_sessions(tmp_path: Path) -> tuple[DataIndex, Path, Path]:
    a = make_session(tmp_path, "a", "2026-12-20_100000")
    b = make_session(tmp_path, "b", "2026-12-21_100000")
    for n in (1, 2, 3):
        add_shot(a, n, payload=n == 1)
    add_shot(b, 1, club="DR")
    add_missed(b, 2)
    return DataIndex(tmp_path), a, b


def _all(index: DataIndex, *folders: Path) -> list[RecordSummary]:
    return index.records(folders)


def test_one_record(two_sessions: tuple[DataIndex, Path, Path]) -> None:
    index, a, _ = two_sessions
    r1 = _all(index, a)[0]
    others = snapshot(r1.folder)
    result = Editor(index).apply([r1], LabelEdit("note", "Ball hit the toe"))
    assert result.ok and len(result.written) == 1 and not result.submitted
    assert result.written[0].note == "Ball hit the toe"  # the new summary from the index
    assert index.records([a])[0].note == "Ball hit the toe"
    labels = read_labels(r1.folder)
    last = labels.history[-1]
    assert (last.field, last.old, last.new, last.source, last.utc) == (
        "note",
        "",
        "Ball hit the toe",
        "browser",
        result.utc,
    )
    after = snapshot(r1.folder)
    changed = {k for k in after if after[k] != others.get(k)}
    assert changed == {"labels.json"}  # only labels.json changes; no temporary file stays


def test_bulk_edit_and_undo(two_sessions: tuple[DataIndex, Path, Path]) -> None:
    index, a, b = two_sessions
    records = _all(index, a, b)
    editor = Editor(index)
    result = editor.apply(records, LabelEdit("club", "DR"))
    assert len(result.written) == 4 and len(result.unchanged) == 1  # b/1 had DR already
    assert result.text == "4 records changed; 1 record not changed"
    for r in records:
        labels = read_labels(r.folder)
        assert labels.club == "DR"
        browser = [h for h in labels.history if h.source == "browser"]
        if r.session_folder == b and r.number == 1:
            assert browser == []
            continue
        (entry,) = browser  # one history entry for each record
        assert entry.utc == result.utc and entry.field == "club"
    # Undo of one record (format 5.2): back to 7i, with a "key" entry; a second undo redoes.
    r = records[0]
    undo = editor.undo(r)
    assert undo.written[0].club == "7i"
    labels = read_labels(r.folder)
    assert labels.history[-1].source == "key" and labels.history[-1].new == "7i"
    assert editor.undo(r).written[0].club == "DR"
    # The other records keep the bulk change.
    assert read_labels(records[1].folder).club == "DR"


def test_undo_reverts_only_the_last_change(
    two_sessions: tuple[DataIndex, Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    index, a, _ = two_sessions
    monkeypatch.setattr(edit_mod, "utc_now", lambda: "2026-12-20T19:40:00.000000Z")
    editor = Editor(index)
    r = _all(index, a)[1]
    first = editor.apply([r], LabelEdit("club", "PW"))
    second = editor.apply([r], LabelEdit("ball", "radar"))
    assert first.utc < second.utc  # two changes, also with the same clock value
    assert len(last_user_group(read_labels(r.folder))) == 1
    editor.undo(r)
    labels = read_labels(r.folder)
    assert (labels.club, labels.ball) == ("PW", "normal")


def test_undo_with_nothing_to_undo(two_sessions: tuple[DataIndex, Path, Path]) -> None:
    index, a, _ = two_sessions
    r = _all(index, a)[0]
    result = Editor(index).undo(r)
    assert result.unchanged == (r,) and result.ok
    assert read_labels(r.folder).club == "7i"  # the "capture" entries are not undone


def test_mark_bad_and_clear(two_sessions: tuple[DataIndex, Path, Path]) -> None:
    index, a, b = two_sessions
    records = _all(index, a, b)
    files = {r.folder: sorted(p.name for p in r.folder.iterdir()) for r in records}
    editor = Editor(index)
    assert len(editor.mark_bad(records, True).written) == 5
    assert all(r.bad_capture for r in index.records([a, b]))
    assert all(read_labels(r.folder).bad_capture for r in records)
    assert {r.folder: sorted(p.name for p in r.folder.iterdir()) for r in records} == files
    assert len(editor.mark_bad(records[:2], False).written) == 2
    assert [r.bad_capture for r in index.records([a, b])] == [False, False, True, True, True]


def test_session_in_use_is_refused(two_sessions: tuple[DataIndex, Path, Path]) -> None:
    index, a, b = two_sessions
    records = _all(index, a, b)
    lock = SessionLock.acquire(a)  # another app has session a open
    before = snapshot(a)
    try:
        result = Editor(index).apply(records, LabelEdit("player", "Ann"))
    finally:
        lock.release()
    assert not result.ok and len(result.errors) == 3 and len(result.written) == 2
    assert "is open in a FlopShot app" in result.errors[0].text
    assert "3 records not changed because of an error" in result.text
    assert snapshot(a) == before
    assert all(read_labels(r.folder).player == "Ann" for r in records if r.session_folder == b)


def test_running_session_goes_through_the_core(
    two_sessions: tuple[DataIndex, Path, Path],
) -> None:
    index, a, b = two_sessions
    running = FakeRunning(a)
    records = _all(index, a, b)
    lock = SessionLock.acquire(a)  # the app holds the lock of its session
    before = snapshot(a)
    try:
        result = Editor(index, running).apply(records, LabelEdit("ball", "radar"))
    finally:
        lock.release()
    assert snapshot(a) == before  # the browser did not write the running session
    assert len(result.submitted) == 3 and len(result.written) == 2 and result.ok
    assert [(n, k) for n, k, _ in running.sent] == [(1, "shot"), (2, "shot"), (3, "shot")]
    for _, _, labels in running.sent:
        assert labels.ball == "radar"
        assert labels.history[-1].source == "browser" and labels.history[-1].utc == result.utc
    assert "sent to the running session" in result.text
    # Undo of a record of the running session also goes to the core.
    Editor(index).apply([records[0]], LabelEdit("club", "SW"))  # before the session ran
    undo = Editor(index, running).undo(records[0])
    assert undo.submitted == (records[0],)
    labels = running.sent[-1][2]
    assert labels.club == "7i" and labels.history[-1].source == "key"
    assert read_labels(records[0].folder).club == "SW"  # the core writes it, not the browser


def test_bad_values_are_refused_before_any_change(
    two_sessions: tuple[DataIndex, Path, Path],
) -> None:
    index, a, _ = two_sessions
    records = _all(index, a)
    before = snapshot(a)
    editor = Editor(index)
    with pytest.raises(ValueError):
        editor.apply(records, LabelEdit("ball", "golf"))
    with pytest.raises(ValueError):
        editor.apply(records, LabelEdit("reports.bad_capture", "yes"))
    with pytest.raises(ValueError):
        editor.apply(records, LabelEdit("colour", "red"))  # type: ignore[arg-type]
    assert snapshot(a) == before


def test_damaged_labels_give_an_error(two_sessions: tuple[DataIndex, Path, Path]) -> None:
    index, a, _ = two_sessions
    records = _all(index, a)
    (records[1].folder / "labels.json").write_text("{", encoding="utf-8")
    result = Editor(index).apply(records, LabelEdit("club", "SW"))
    assert len(result.written) == 2 and len(result.errors) == 1
    assert result.errors[0].record.number == 2


def test_running_session_edit_starts_from_the_known_labels(tmp_path: Path) -> None:
    """Review fix 1: the editor starts from ``known_labels`` of the running session (the
    labels of the last LabelsChanged), not from an old labels.json."""
    from flopshot.storage import labels as lab

    root = tmp_path
    session = make_session(root, "live", end_utc=None)
    add_shot(session, 1)
    index = DataIndex(root)
    (rec,) = index.records([session])
    known = lab.set_field(
        read_labels(rec.folder), "club", "DR", lab.BROWSER, "2026-12-20T19:40:00.000000Z"
    )

    class Running:
        folder = session
        sent: list[Labels] = []

        def submit_labels(self, number: int, kind: str, labels: Labels) -> None:
            self.sent.append(labels)

        def known_labels(self, number: int) -> Labels | None:
            return known if number == 1 else None

    running = Running()
    Editor(index, running).apply([rec], LabelEdit("player", "Ann"))
    (sent,) = running.sent
    assert (sent.club, sent.player) == ("DR", "Ann")
    assert sent.history[: len(known.history)] == known.history
