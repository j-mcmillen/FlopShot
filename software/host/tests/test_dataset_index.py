"""The dataset index and the filter (flopshot.dataset.index)."""

from __future__ import annotations

import json
import shutil
from datetime import date
from pathlib import Path

import pytest
from conftest import EXAMPLE
from dataset_rig import add_missed, add_shot, make_session, snapshot, write_json

from flopshot.dataset.index import DataIndex, Filter, apply, local_date
from flopshot.storage.lock import LOCK_FILE, SessionLock


def test_example_session() -> None:
    index = DataIndex(EXAMPLE.parent)
    (s,) = index.sessions()
    assert (s.name, s.records, s.is_running, s.partial) == ("example", 1, False, 0)
    assert s.end_utc == "2026-12-20T19:32:05.123456Z"
    (r,) = index.records([s.folder])
    assert (r.number, r.kind, r.verdict, r.trigger, r.club, r.ball, r.player) == (
        1,
        "shot",
        "pass",
        "radar",
        "7i",
        "normal",
        "Justin",
    )
    assert r.real_shot and r.failed_checks == () and (r.status_a, r.status_b) == ("ok", "ok")
    assert not r.false_trigger and not r.bad_capture and r.note == "" and not r.can_undo
    assert r.session_folder == s.folder and r.folder == s.folder / "records" / "0001_shot"
    assert index.problems == []


def test_records_and_fields(tmp_path: Path) -> None:
    s = make_session(tmp_path)
    add_shot(s, 1)
    add_shot(s, 2, failed=("frame_b", "ball_seen_b"), club="DR", player="Ann")
    add_shot(s, 3, trigger="manual", false_trigger=True, note="Practice swing")
    add_missed(s, 4, bad_capture=True)
    recs = DataIndex(tmp_path).records([s])
    assert [r.number for r in recs] == [1, 2, 3, 4]
    r2 = recs[1]
    assert r2.verdict == "fail" and r2.failed_checks == ("frame_b", "ball_seen_b")
    assert not r2.real_shot and r2.status_b == "missing" and r2.club == "DR"
    assert (
        recs[2].trigger == "manual" and recs[2].false_trigger and recs[2].note == "Practice swing"
    )
    m = recs[3]
    assert (m.kind, m.verdict, m.trigger, m.real_shot, m.missed_status) == (
        "missed",
        None,
        None,
        False,
        "failed",
    )
    assert m.bad_capture and m.verdict_or_missed == "missed"


def test_damaged_and_partial_records_are_skipped(tmp_path: Path) -> None:
    s = make_session(tmp_path)
    add_shot(s, 1)
    bad_json = add_shot(s, 2)
    (bad_json / "shot.json").write_text("{not json", encoding="utf-8")
    no_labels = add_shot(s, 3)
    (no_labels / "labels.json").unlink()
    other_format = add_shot(s, 4)
    write_json(other_format / "labels.json", {"format": "other", "format_version": 1})
    later_version = add_shot(s, 5)
    data = json.loads((later_version / "shot.json").read_text("utf-8"))
    data["format_version"] = 99
    write_json(later_version / "shot.json", data)
    wrong_kind = add_missed(s, 6)
    (wrong_kind / "missed.json").rename(wrong_kind / "shot.json")
    partial = add_shot(s, 7)
    partial.rename(partial.with_name("0007_shot.partial"))
    (s / "records" / "notes.txt").write_text("not a record", encoding="utf-8")
    (s / "records" / "0008_other").mkdir()

    index = DataIndex(tmp_path)
    recs = index.records([s])
    assert [r.number for r in recs] == [1]
    problems = {p.path.name: p.text for p in index.problems}
    assert set(problems) == {"0002_shot", "0003_shot", "0004_shot", "0005_shot", "0006_missed"}
    assert "not valid JSON" in problems["0002_shot"]
    assert "missing" in problems["0003_shot"]
    assert "format_version 99" in problems["0005_shot"]
    (summary,) = index.sessions()
    assert (summary.records, summary.partial, summary.problems) == (6, 1, 5)


def test_session_with_damaged_session_json(tmp_path: Path) -> None:
    s = make_session(tmp_path, "broken", "2026-12-21_090000")
    add_shot(s, 1)
    (s / "session.json").write_text("", encoding="utf-8")
    (tmp_path / "reports").mkdir()  # not a session: no session.json, not a session name
    (tmp_path / "2026-12-21_100000_no-records").mkdir()  # no records folder: not a session
    index = DataIndex(tmp_path)
    (summary,) = index.sessions()
    assert summary.name == "broken" and summary.start_utc.endswith("Z")
    assert summary.problems == 1
    assert [r.number for r in index.records([s])] == [1]
    assert index.problems[0].path == s


def test_refresh_reads_changes_only(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    s = make_session(tmp_path)
    add_shot(s, 1)
    add_shot(s, 2)
    index = DataIndex(tmp_path)
    assert len(index.records([s])) == 2
    add_shot(s, 3)
    assert len(index.records([s])) == 2  # cached until refresh
    labels = json.loads((s / "records/0001_shot/labels.json").read_text("utf-8"))
    labels["club"] = "PW"
    labels["note"] = "changed"
    write_json(s / "records/0001_shot/labels.json", labels)
    shutil.rmtree(s / "records/0002_shot")

    import flopshot.dataset.index as ix

    calls: list[int] = []
    real = ix._summarise
    monkeypatch.setattr(ix, "_summarise", lambda *a: calls.append(a[2]) or real(*a))
    index.refresh(s)
    recs = index.records([s])
    assert [(r.number, r.club) for r in recs] == [(1, "PW"), (3, "7i")]
    assert sorted(calls) == [1, 3]  # record 2 was removed; nothing else was read again


def test_session_json_change_updates_names(tmp_path: Path) -> None:
    s = make_session(tmp_path, end_utc=None)
    add_shot(s, 1)
    index = DataIndex(tmp_path)
    assert index.records([s])[0].session_name == "tests"
    data = json.loads((s / "session.json").read_text("utf-8"))
    data.update(name="renamed", end_utc="2026-12-20T21:00:00.000000Z")
    write_json(s / "session.json", data)
    (summary,) = index.sessions()
    assert summary.name == "renamed" and summary.end_utc == "2026-12-20T21:00:00.000000Z"
    assert index.records([s])[0].session_name == "renamed"


def test_running_session_and_no_write(tmp_path: Path) -> None:
    a = make_session(tmp_path, "a", "2026-12-20_100000", end_utc="2026-12-20T11:00:00.000000Z")
    b = make_session(tmp_path, "b", "2026-12-20_120000")
    add_shot(a, 1)
    add_shot(b, 1)
    before = snapshot(tmp_path)
    index = DataIndex(tmp_path)
    summaries = index.sessions()
    index.records([a, b])
    assert snapshot(tmp_path) == before  # the index made no file (also no session.lock)
    assert [x.is_running for x in summaries] == [False, False]
    lock = SessionLock.acquire(a)  # as the app that records session a
    try:
        sa = index.session(a)
        assert sa is not None and sa.is_running and sa.end_utc is None
    finally:
        lock.release()
    sa = index.session(a)
    assert sa is not None and not sa.is_running and sa.end_utc is not None
    assert (a / LOCK_FILE).exists()


def test_several_sessions_are_ordered(tmp_path: Path) -> None:
    late = make_session(tmp_path, "late", "2026-12-22_080000", start_utc="2026-12-22T07:00:00.0Z")
    early = make_session(tmp_path, "early", "2026-12-21_080000", start_utc="2026-12-21T07:00:00.0Z")
    for s in (late, early):
        add_shot(s, 2)
        add_shot(s, 1)
    index = DataIndex(tmp_path)
    assert [s.name for s in index.sessions()] == ["early", "late"]
    recs = index.records([late, early, late])
    assert [(r.session_name, r.number) for r in recs] == [
        ("early", 1),
        ("early", 2),
        ("late", 1),
        ("late", 2),
    ]


def test_read_threads_give_the_same_records(tmp_path: Path) -> None:
    s = make_session(tmp_path)
    for n in range(1, 81):
        add_shot(s, n, club="7i" if n % 2 else "DR")
    (s / "records/0040_shot/shot.json").write_text("x", encoding="utf-8")
    one = DataIndex(tmp_path).records([s])
    threaded = DataIndex(tmp_path, read_threads=4)
    assert threaded.records([s]) == one and len(one) == 79
    assert len(threaded.problems) == 1


# ---------------------------------------------------------------- filter


@pytest.fixture
def filter_records(tmp_path: Path) -> list:
    a = make_session(tmp_path, "a", "2026-12-20_100000", start_utc="2026-12-20T10:00:00.0Z")
    b = make_session(tmp_path, "b", "2026-12-21_100000", start_utc="2026-12-21T10:00:00.0Z")
    add_shot(a, 1, club="7i", player="Justin", created_utc="2026-12-20T12:00:00.000000Z")
    add_shot(
        a,
        2,
        club="DR",
        player="Ann",
        failed=("frame_a",),
        note="Ball out of the image",
        created_utc="2026-12-20T12:01:00.000000Z",
    )
    add_missed(a, 3, club=None, created_utc="2026-12-20T12:02:00.000000Z")
    add_shot(
        b,
        1,
        trigger="manual",
        ball="radar",
        false_trigger=True,
        created_utc="2026-12-21T12:00:00.000000Z",
    )
    add_shot(
        b,
        2,
        failed=("ball_seen_b",),
        bad_capture=True,
        created_utc="2026-12-21T12:01:00.000000Z",
    )
    return DataIndex(tmp_path).records([a, b])


def _ids(records: list) -> list[tuple[str, int]]:
    return [(r.session_name, r.number) for r in records]


def test_filter_fields(filter_records: list) -> None:
    recs = filter_records
    a_folder = recs[0].session_folder
    assert _ids(apply(recs, Filter())) == _ids(recs)
    assert _ids(apply(recs, Filter(sessions={a_folder}))) == [("a", 1), ("a", 2), ("a", 3)]
    assert _ids(apply(recs, Filter(verdicts={"missed"}))) == [("a", 3)]
    assert _ids(apply(recs, Filter(verdicts={"fail", "missed"}))) == [("a", 2), ("a", 3)]
    assert _ids(apply(recs, Filter(clubs={"DR"}))) == [("a", 2)]
    assert _ids(apply(recs, Filter(clubs={None}))) == [("a", 3)]
    assert _ids(apply(recs, Filter(balls={"radar"}))) == [("b", 1)]
    assert _ids(apply(recs, Filter(players={"Ann", "Nobody"}))) == [("a", 2)]
    assert _ids(apply(recs, Filter(false_trigger=True))) == [("b", 1)]
    assert len(apply(recs, Filter(false_trigger=False))) == 4
    assert _ids(apply(recs, Filter(bad_capture=True))) == [("b", 2)]
    assert _ids(apply(recs, Filter(failed_check={"frame_a", "ball_seen_b"}))) == [
        ("a", 2),
        ("b", 2),
    ]
    assert _ids(apply(recs, Filter(text="OUT OF"))) == [("a", 2)]
    # AND between the fields
    assert _ids(apply(recs, Filter(sessions={a_folder}, verdicts={"pass"}))) == [("a", 1)]
    # Empty sets and an empty text do not filter
    assert len(apply(recs, Filter(verdicts=set(), clubs=set(), text=""))) == 5


def test_filter_dates_are_local(filter_records: list) -> None:
    recs = filter_records
    days = sorted({local_date(r.created_utc) for r in recs})
    first, last = days[0], days[-1]
    assert first is not None and last is not None
    only_first = apply(recs, Filter(date_from=first, date_to=first))
    assert {local_date(r.created_utc) for r in only_first} == {first}
    assert len(apply(recs, Filter(date_from=last))) == len(
        [r for r in recs if local_date(r.created_utc) == last]
    )
    assert apply(recs, Filter(date_to=date(2000, 1, 1))) == []


def test_filter_description(filter_records: list) -> None:
    assert Filter().describe() == "all records"
    text = Filter(
        sessions={filter_records[0].session_folder},
        verdicts={"pass", "fail"},
        clubs={None, "7i"},
        bad_capture=False,
        date_from=date(2026, 12, 20),
        text="ball",
    ).describe()
    assert "sessions 2026-12-20_100000_a" in text
    assert "verdict fail or pass" in text and "club (not known) or 7i" in text
    assert "bad capture no" in text and "from 2026-12-20" in text and "'ball'" in text


def test_a_transient_read_error_is_not_cached(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review data-read F2: a sharing violation (Windows) when the index reads labels.json
    hides the record only until the next read, not until the file changes."""
    s = make_session(tmp_path)
    add_shot(s, 1)
    add_shot(s, 2)
    index = DataIndex(tmp_path)
    real = Path.read_bytes
    calls = {"n": 0}

    def flaky(self: Path) -> bytes:
        if self.name == "labels.json" and self.parent.name == "0002_shot" and calls["n"] == 0:
            calls["n"] += 1
            raise PermissionError(32, "The process cannot access the file (sharing violation)")
        return real(self)

    monkeypatch.setattr(Path, "read_bytes", flaky)
    assert [r.number for r in index.records([s])] == [1]  # not readable now: skipped
    assert "cannot be read" in index.problems[0].text
    monkeypatch.setattr(Path, "read_bytes", real)
    assert [r.number for r in index.records([s])] == [1, 2]  # the next read has it
    index.refresh(s)
    assert [r.number for r in index.records([s])] == [1, 2]
    assert index.problems == []
