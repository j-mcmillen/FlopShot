"""A refused rename of a record folder does not delay the next shots (issue #433).

The tests put a ``PermissionError`` into ``os.rename``, as Windows gives it while an antivirus
has a file of the folder open. The waits are real (no patched ``time.sleep``): the tests compare
the times with a limit, thus this file is in ``TIME_LIMIT_FILES`` of ``tiers.py``.
"""

from __future__ import annotations

import os
import queue
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from core_rig import Rig, ball_image
from test_live_analysis import FakeBridge, _build_from_example, _real_writer_rig
from test_storage_calibration_record import calibration_record
from test_storage_factory import shot_record

from flopshot.core import outputs as out
from flopshot.storage import fileio
from flopshot.storage import writer as writer_mod
from flopshot.storage.reader import read_events
from flopshot.storage.session import Session
from flopshot.storage.writer import StorageWriter, WriteResult, WriteState

FIXED = "2026-12-24T19:30:40.000000Z"
LIMIT_S = 2.0
"""The limit for the next shots: the target of the shot data (capture app design, section 7).
A refused rename with the old time (20 s in the writer thread) is far above it."""
USER_FOLDER = "C:\\Users\\somebody\\FlopShot"


class Refused:
    """``os.rename`` of the ``.partial`` folders in ``names`` fails with ``error``."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.names: set[str] = set()
        self.error: Callable[[], OSError] = lambda: PermissionError(
            13, "Access is denied", USER_FOLDER, None, USER_FOLDER
        )
        self.tries: dict[str, int] = {}
        real = os.rename

        def rename(src: Any, dst: Any) -> None:
            name = Path(src).name
            if name in self.names:
                self.tries[name] = self.tries.get(name, 0) + 1
                raise self.error()
            real(src, dst)

        monkeypatch.setattr(fileio.os, "rename", rename)

    def lock(self, name: str, seconds: float) -> None:
        """Refuse the rename of ``name`` for ``seconds``, from now."""
        self.names = {name}
        timer = threading.Timer(seconds, self.names.clear)
        timer.daemon = True
        timer.start()


@pytest.fixture
def refused(monkeypatch: pytest.MonkeyPatch) -> Refused:
    return Refused(monkeypatch)


@pytest.fixture
def session(tmp_path: Path) -> Iterator[Session]:
    s = Session.create(tmp_path, "rename", computer="PC", now=lambda: FIXED)
    yield s
    s.close()


def drain(w: StorageWriter) -> list[WriteResult]:
    items = []
    while True:
        try:
            items.append(w.results.get_nowait())
        except queue.Empty:
            return items


# ---------------------------------------------------------------- the writer


def test_the_next_records_are_written_on_time_while_a_rename_is_refused(
    session: Session, refused: Refused
) -> None:
    refused.names = {"0001_shot.partial"}
    with StorageWriter(session.folder, session.events) as w:
        w.submit(shot_record(session.allocate_record("shot")))
        for number in range(2, 6):
            start = time.perf_counter()
            w.submit(shot_record(session.allocate_record("shot")))
            while True:  # the first pass also waits for the short first time of record 1
                result = w.results.get(timeout=30.0)
                if result.number == number:
                    break
                assert (result.number, result.state) == (1, WriteState.RENAME_PENDING)
                (warning,) = result.warnings
                assert result.path == session.records_dir / "0001_shot.partial"
            assert result.state is WriteState.WRITTEN
            took = time.perf_counter() - start
            assert took < LIMIT_S
        assert w.pending_renames == [session.records_dir / "0001_shot.partial"]
        assert drain(w) == []  # RENAME_PENDING came one time only
        assert warning == (
            "the rename to 0001_shot was refused (PermissionError: [Errno 13] Access is "
            "denied); the writer tries again"
        )

        refused.names = set()
        done = w.results.get(timeout=30.0)  # a try when there is no work
        assert (done.kind, done.number, done.state) == ("shot", 1, WriteState.WRITTEN)
        assert done.path == session.records_dir / "0001_shot" and done.path.is_dir()
        assert done.warnings == (warning,)
        assert w.pending_renames == []
    assert drain(w) == []  # exactly one WRITTEN
    events, _ = read_events(session.events_path)
    assert [e["record"] for e in events if e["type"] == "record"] == [2, 3, 4, 5, 1]
    errors = [e["text"] for e in events if e["type"] == "error"]
    assert errors == [f"record 1 (shot): {warning}"]
    assert not any("somebody" in text for text in errors)


def test_more_pending_renames_get_one_try_each_and_no_wait(
    session: Session, refused: Refused, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("RENAME_IDLE_FIRST_S", "RENAME_IDLE_RETRY_S"):  # only the tries of the items
        monkeypatch.setattr(writer_mod, name, 60.0)
    count = 8
    refused.names = {f"{n:04d}_shot.partial" for n in range(1, count + 1)}
    waits: list[float] = []
    real_sleep = time.sleep

    def sleep(seconds: float) -> None:
        waits.append(seconds)
        real_sleep(seconds)

    with StorageWriter(session.folder, session.events) as w:
        monkeypatch.setattr(fileio.time, "sleep", sleep)
        for _ in range(count):
            w.submit(shot_record(session.allocate_record("shot")))
        assert w.wait_idle(60.0)
        assert len(w.pending_renames) == count
        # Each refused record waits its own short first time, one time.
        assert sum(waits) == pytest.approx(count * fileio.RENAME_FIRST_BUDGET_S)
        waits.clear()
        before = dict(refused.tries)
        drain(w)
        start = time.perf_counter()
        w.submit(shot_record(session.allocate_record("shot")))
        result = w.results.get(timeout=30.0)
        took = time.perf_counter() - start
        assert took < LIMIT_S
        assert (result.number, result.state) == (count + 1, WriteState.WRITTEN)
        assert waits == []
        assert refused.tries == {name: n + 1 for name, n in before.items()}
        refused.names = set()
    assert [r.number for r in drain(w)] == list(range(1, count + 1))


def test_a_short_lock_delays_its_own_record_only_a_short_time(
    session: Session, refused: Refused
) -> None:
    """A lock a little longer than the first time of 0.2 s: the first idle try comes soon."""
    # The next shots wait for this time: it must stay small against their target (2 s).
    assert fileio.RENAME_FIRST_BUDGET_S <= 0.25
    name = "0001_shot.partial"
    refused.names = {name}
    with StorageWriter(session.folder, session.events) as w:
        w.submit(shot_record(session.allocate_record("shot")))
        # The lock ends a short time after the first time budget. The test waits for the
        # pending result first: the time of the write and of the first tries is different on
        # each computer (on Windows a lock of 0.25 s from the start ended before the last
        # first try, and the record had only one result).
        assert w.results.get(timeout=30.0).state is WriteState.RENAME_PENDING
        start = time.perf_counter()
        refused.lock(name, 0.05)
        assert w.results.get(timeout=30.0).state is WriteState.WRITTEN
        took = time.perf_counter() - start
    assert took < 0.7  # the idle try after 0.1 s; with a first idle try after 1 s: 1.0 s


def test_the_idle_tries_become_slower_and_start_again_with_a_new_record(
    session: Session, refused: Refused, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A rename that stays refused does not make the writer thread busy."""
    monkeypatch.setattr(fileio, "RENAME_BUDGET_S", 0.0)  # a short close
    first, second = "0001_shot.partial", "0002_shot.partial"
    refused.names = {first, second}
    with StorageWriter(session.folder, session.events) as w:
        w.submit(shot_record(session.allocate_record("shot")))
        assert w.results.get(timeout=30.0).state is WriteState.RENAME_PENDING
        tries = refused.tries[first]
        time.sleep(3.0)
        # After 0.1, 0.3, 0.7, 1.5 and 2.5 s: 5 tries, and 2 more for a slow computer.
        assert 2 <= refused.tries[first] - tries <= 7
        assert w._idle_wait_s == writer_mod.RENAME_IDLE_RETRY_S
        w.submit(shot_record(session.allocate_record("shot")))
        assert w.results.get(timeout=30.0).state is WriteState.RENAME_PENDING
        tries = refused.tries[second]
        time.sleep(0.6)
        assert refused.tries[second] - tries >= 1  # not after 1 s


def test_a_refused_rename_of_a_calibration_record_does_not_delay_the_next_shot(
    session: Session, refused: Refused
) -> None:
    refused.names = {"0001_calibration.partial"}
    with StorageWriter(session.folder, session.events) as w:
        start = time.perf_counter()
        w.submit(calibration_record(session.allocate_calibration()))
        w.submit(shot_record(session.allocate_record("shot")))
        first, second = (w.results.get(timeout=30.0) for _ in range(2))
        took = time.perf_counter() - start
        assert took < LIMIT_S
        assert (first.kind, first.state) == ("calibration", WriteState.RENAME_PENDING)
        assert (second.kind, second.state) == ("shot", WriteState.WRITTEN)
        refused.names = set()
    assert [(r.kind, r.state) for r in drain(w)] == [("calibration", WriteState.WRITTEN)]


def test_a_pending_rename_that_fails_with_another_error_gives_one_failed_result(
    session: Session, refused: Refused
) -> None:
    refused.names = {"0001_shot.partial"}
    with StorageWriter(session.folder, session.events) as w:
        w.submit(shot_record(session.allocate_record("shot")))
        assert w.results.get(timeout=30.0).state is WriteState.RENAME_PENDING
        refused.error = lambda: OSError(5, "Input/output error", USER_FOLDER, None, USER_FOLDER)
        failed = w.results.get(timeout=30.0)
        assert failed.state is WriteState.FAILED and not failed.ok
        assert failed.error == (
            "record 1 (shot): rename: OSError: [Errno 5] Input/output error; "
            "the folder stays .partial"
        )
        assert w.pending_renames == []
    assert drain(w) == []


def test_a_rename_that_is_refused_at_the_close_gives_pending_again(
    session: Session, refused: Refused, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Contract: at ``close`` one more RENAME_PENDING; ``complete_partial_records`` (called by
    ``Session.end`` and ``Session.open``) completes the folder."""
    monkeypatch.setattr(fileio, "RENAME_BUDGET_S", 0.4)
    refused.names = {"0001_shot.partial"}
    w = StorageWriter(session.folder, session.events).start()
    w.submit(shot_record(session.allocate_record("shot")))
    assert w.close(30.0)
    first, last = drain(w)
    assert first.state is last.state is WriteState.RENAME_PENDING
    assert last.ok and last.path == session.records_dir / "0001_shot.partial"
    assert last.warnings[0] == first.warnings[0]
    assert "the folder stays 0001_shot.partial" in last.warnings[1]
    refused.names = set()
    assert session.complete_partial_records() == [1]


@pytest.mark.parametrize("end", ["written", "failed", "close"])
def test_a_pending_rename_counts_in_pending_until_its_last_result_is_delivered(
    session: Session, refused: Refused, monkeypatch: pytest.MonkeyPatch, end: str
) -> None:
    """The session end of the core stops when ``pending`` is 0 and its inbox is empty. The count
    must not become 0 before the results of the record are in the inbox."""
    monkeypatch.setattr(fileio, "RENAME_BUDGET_S", 0.2)
    refused.names = {"0001_shot.partial"}
    seen: list[tuple[str, WriteState | None, int]] = []

    def on_result(result: WriteResult) -> None:
        seen.append((result.kind, result.state, w.pending))

    w = StorageWriter(session.folder, session.events, on_result=on_result)
    record = shot_record(session.allocate_record("shot"))
    with w:
        w.submit(record)
        w.submit_labels(1, "shot", record.labels)
        assert w.wait_idle(30.0)  # does not wait for the rename
        assert w.pending == len(w.pending_renames) == 1
        if end == "written":
            refused.names = set()
        elif end == "failed":
            refused.error = lambda: OSError(5, "Input/output error")
        if end != "close":
            deadline = time.monotonic() + 30.0
            while w.pending and time.monotonic() < deadline:
                time.sleep(0.01)
            assert w.pending == 0 and w.pending_renames == []
    assert w.pending == 0
    assert all(count >= 1 for _, _, count in seen)
    finals = {
        "written": [("task", WriteState.WRITTEN), ("shot", WriteState.WRITTEN)],
        "failed": [("shot", WriteState.FAILED)],
        "close": [("shot", WriteState.RENAME_PENDING)],
    }
    assert [(kind, state) for kind, state, _ in seen] == [
        ("shot", WriteState.RENAME_PENDING),
        ("task", WriteState.RENAME_PENDING),
        *finals[end],
    ]


def test_a_write_without_the_thread_keeps_the_long_time(
    session: Session, refused: Refused, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The session generator calls ``write_now``: no thread tries the rename again later."""
    refused.names = {"0001_shot.partial"}
    waits: list[float] = []
    monkeypatch.setattr(time, "sleep", waits.append)
    w = StorageWriter(session.folder, session.events)
    result = w.write_now(shot_record(session.allocate_record("shot")))
    assert result.state is WriteState.RENAME_PENDING
    assert sum(waits) == pytest.approx(fileio.RENAME_BUDGET_S)


# ---------------------------------------------------------------- the core


def _live(tmp_path: Path, limit_s: float = 10.0) -> tuple[Rig, FakeBridge]:
    """``limit_s``: ``live_analysis_close_s``, the longest wait of the session end."""

    def analyse(_session: Any, folder: Path, _record: Any) -> Any:
        return _build_from_example(int(folder.name[:4]))

    rig = _real_writer_rig(tmp_path, analyse, limit_s)
    bridge = rig.core.opengolfsim
    assert isinstance(bridge, FakeBridge)
    rig.ready()
    return rig, bridge


def _hit(rig: Rig, shot_id: int) -> float:
    """One shot into the core. Returns the time of its record at the writer."""
    t = 5.0 * shot_id
    rig.frame("a", t + 0.035, image=ball_image())
    rig.frame("b", t + 0.035, image=ball_image())
    rig.feed(rig.lines(shot_id, t), at_s=t + 0.2)
    return time.perf_counter()


def _pump(rig: Rig, until: Callable[[], bool], timeout: float = 30.0) -> None:
    """The core thread: handle the inbox until ``until()``."""
    deadline = time.monotonic() + timeout
    while not until():
        if time.monotonic() > deadline:
            pytest.fail("the results did not come in time")
        try:
            rig.core.handle(rig.core.inbox.get(timeout=0.05))
        except queue.Empty:
            continue


def _written(rig: Rig) -> list[tuple[int, bool]]:
    return [(e.number, e.ok) for e in rig.of(out.RecordWritten)]


def test_the_next_shots_get_their_output_on_time_while_a_rename_is_refused(
    tmp_path: Path, refused: Refused
) -> None:
    refused.names = {"0001_shot.partial"}
    rig, bridge = _live(tmp_path)
    try:
        _hit(rig, 1)
        for number in (2, 3):
            start = _hit(rig, number)
            _pump(rig, lambda n=number: (n, True) in bridge.written)
            took = time.perf_counter() - start
            assert took < LIMIT_S
        # Record 1: a warning, and nothing else. The other two have all their events.
        assert _written(rig) == [(2, True), (3, True)]
        assert [e.number for e in rig.of(out.AnalysisWritten) if e.ok] == [2, 3]
        assert bridge.written == [(2, True), (3, True)]  # True: analysis.json is on the disk
        text = (
            "record 1: the rename to 0001_shot was refused (PermissionError: [Errno 13] "
            "Access is denied); the writer tries again"
        )
        assert rig.messages("warning").count(text) == 1
        assert not any("is done" in m for m in rig.messages("info"))

        refused.names = set()
        _pump(rig, lambda: len(bridge.written) == 3)
        assert bridge.written == [(2, True), (3, True), (1, True)]
        assert _written(rig) == [(2, True), (3, True), (1, True)]
        assert [e.number for e in rig.of(out.AnalysisWritten) if e.ok] == [2, 3, 1]
        (done,) = [m for m in rig.messages("info") if "the rename to" in m]
        assert done.startswith("record 1: the rename to 0001_shot is done, ")
        assert done.endswith(" s after the start of the write")
        assert rig.messages("warning").count(text) == 1
        assert not any("somebody" in m for m in rig.messages())
    finally:
        rig.core.end_session()
        rig.real_writer.close(30.0)  # type: ignore[attr-defined]


def test_a_rename_that_is_refused_until_the_session_end_gives_no_output(
    tmp_path: Path, refused: Refused, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(fileio, "RENAME_BUDGET_S", 0.2)
    refused.names = {"0001_shot.partial"}
    rig, bridge = _live(tmp_path, 0.3)
    try:
        _hit(rig, 1)
        _hit(rig, 2)
        _pump(rig, lambda: (2, True) in bridge.written)
        rig.core._link = None  # no grace time at the end
        rig.core.end_session()
    finally:
        rig.real_writer.close(30.0)  # type: ignore[attr-defined]
    assert bridge.written == [(2, True)]  # the shot with the refused rename is not sent
    assert _written(rig) == [(2, True)]
    assert any("no live analysis result (records 1)" in m for m in rig.messages("warning"))
    refused.names = set()
    assert rig.session.complete_partial_records() == [1]


def test_the_session_end_waits_for_a_refused_rename(tmp_path: Path, refused: Refused) -> None:
    """The session ends directly after the shot. The core stays until the rename is done: the
    shot gets its analysis and its output."""
    rig, bridge = _live(tmp_path)
    try:
        refused.lock("0001_shot.partial", 1.0)
        _hit(rig, 1)
        rig.core.end_session()
        assert bridge.written == [(1, True)]  # True: analysis.json is on the disk
        assert _written(rig) == [(1, True)]
        assert [(e.number, e.ok) for e in rig.of(out.AnalysisWritten)] == [(1, True)]
        assert (rig.session.records_dir / "0001_shot" / "analysis.json").is_file()
        assert not any("no live analysis result" in m for m in rig.messages("warning"))
    finally:
        rig.real_writer.close(30.0)  # type: ignore[attr-defined]


def test_the_session_end_does_not_wait_longer_than_its_limit_for_a_refused_rename(
    tmp_path: Path, refused: Refused
) -> None:
    refused.names = {"0001_shot.partial"}
    limit_s = 0.8
    rig, bridge = _live(tmp_path, limit_s)
    try:
        _hit(rig, 1)
        rig.core._link = None  # no grace time at the end
        start = time.perf_counter()
        rig.core.end_session()
        took = time.perf_counter() - start
        assert limit_s <= took < limit_s + LIMIT_S
        assert any("no live analysis result (records 1)" in m for m in rig.messages("warning"))
        refused.names = set()
    finally:
        rig.real_writer.close(30.0)  # type: ignore[attr-defined]
    assert bridge.written == [] and _written(rig) == []
    folder = rig.session.records_dir / "0001_shot"
    assert (folder / "shot.json").is_file()  # the close of the writer completed the folder
    assert not (folder / "analysis.json").exists()


def test_the_messages_of_a_waiting_rename_name_the_kind_of_the_record(tmp_path: Path) -> None:
    """A calibration record, a failed rename and a waiting change of labels.json."""
    rig = Rig(tmp_path)
    pending, folder = WriteState.RENAME_PENDING, rig.session.folder

    def give(kind: str, number: int, ok: bool, state: WriteState, seconds: float) -> None:
        path = folder / f"{number:04d}_{kind}"
        error = None if ok else "rename: OSError"
        rig.core.handle(WriteResult(kind, number, ok, path, error, seconds, state=state))

    give("calibration", 1, True, pending, 0.3)
    give("missed", 1, True, pending, 0.3)
    give("task", 2, True, pending, 0.0)  # labels.json of record 2: no message of its own
    give("task", 2, True, WriteState.WRITTEN, 0.0)
    give("calibration", 1, True, WriteState.WRITTEN, 12.34)
    give("missed", 1, False, WriteState.FAILED, 3.0)
    give("shot", 3, True, WriteState.WRITTEN, 0.1)  # its rename never waited
    assert [m for m in rig.messages("info") if "rename" in m] == [
        "calibration 1: the rename to 0001_calibration is done, 12.3 s after the start of the write"
    ]
