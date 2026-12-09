"""Durability of the storage writer: the review proofs as regression tests.

Proofs of /review-m3 storage-durability (P1-P9) and storage-format (F1): the queue and close,
a failed callback, a fault at each file, a refused rename (rename pending), never a lost shot.
"""

from __future__ import annotations

import fnmatch
import json
import os
import queue
import threading
import time
from pathlib import Path

import numpy as np
import pytest
from conftest import ANALYSIS_FILE_PATTERNS, EXAMPLE
from test_storage_factory import shot_record

from flopshot.storage import fileio
from flopshot.storage import labels as lb
from flopshot.storage import writer as writer_mod
from flopshot.storage.reader import read_events, read_labels, read_record, read_session, read_shot
from flopshot.storage.session import Session
from flopshot.storage.writer import StorageWriter, WriteResult, WriteState

FIXED = "2026-12-20T19:30:40.000000Z"
T1 = "2026-12-20T19:31:00.000000Z"


@pytest.fixture
def session(tmp_path: Path):
    s = Session.create(tmp_path, "proof", computer="PC", now=lambda: FIXED)
    yield s
    s.close()


@pytest.fixture
def no_sleep(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """time.sleep does not wait; the list gets each wanted wait."""
    waits: list[float] = []
    monkeypatch.setattr(time, "sleep", waits.append)
    return waits


def drain(w: StorageWriter) -> list[WriteResult]:
    out = []
    while True:
        try:
            out.append(w.results.get_nowait())
        except queue.Empty:
            return out


# ------------------------------------------------------------ queue and thread


def test_submit_racing_close_does_not_lose_the_item(session: Session) -> None:
    """P1: the item is put in the queue in the lock, thus never after the stop marker."""
    w = StorageWriter(session.folder, session.events)
    rec = shot_record(session.allocate_record("shot"))
    entered, gate = threading.Event(), threading.Event()

    class SlowQueue(queue.Queue):
        def put(self, item, block=True, timeout=None):  # noqa: ANN001
            if item is not None:
                entered.set()
                gate.wait(2)  # the submit thread pauses in put()
            super().put(item)

    w._queue = SlowQueue()
    w.start()
    t = threading.Thread(target=w.submit, args=(rec,))
    t.start()
    assert entered.wait(2)
    closer = threading.Thread(target=w.close, args=(10,))
    closer.start()  # close() must wait for the lock that submit() holds
    time.sleep(0.05)
    gate.set()
    t.join(5)
    closer.join(10)
    assert not w._thread.is_alive()
    assert w.pending == 0
    assert (session.records_dir / "0001_shot" / "shot.json").exists()


def test_base_exception_in_the_callback_does_not_stop_the_thread(session: Session) -> None:
    """P6: the callback raises KeyboardInterrupt; the thread continues, pending goes to 0."""
    calls: list[int | None] = []

    def callback(res: WriteResult) -> None:
        calls.append(res.number)
        raise KeyboardInterrupt

    w = StorageWriter(session.folder, session.events, on_result=callback).start()
    w.submit(shot_record(session.allocate_record("shot")))
    w.submit(shot_record(session.allocate_record("shot")))
    assert w.wait_idle(10)
    assert w._thread.is_alive() and w.pending == 0
    assert w.close(10)
    assert calls == [1, 2]


def test_wait_idle_in_the_callback_raises(session: Session) -> None:
    """P7: wait_idle in the writer thread would wait for itself: RuntimeError, no stall."""
    got: list[str] = []

    def callback(res: WriteResult) -> None:
        try:
            w.wait_idle(5)
        except RuntimeError as exc:
            got.append(str(exc))

    w = StorageWriter(session.folder, session.events, on_result=callback).start()
    w.submit(shot_record(session.allocate_record("shot")))
    t0 = time.perf_counter()
    assert w.close(10)
    assert time.perf_counter() - t0 < 4
    assert len(got) == 1 and "writer thread" in got[0]


# ------------------------------------------------------------ faults while writing


@pytest.mark.parametrize("fail_at", range(9))
def test_fault_at_each_file_leaves_partial_or_complete(
    session: Session, monkeypatch: pytest.MonkeyPatch, fail_at: int
) -> None:
    """P3: a disk error at any file write: a .partial folder, never a damaged record."""
    rec = shot_record(session.allocate_record("shot"), frames=2)
    real = writer_mod._write_file
    names_written: list[str] = []

    def failing(path: Path, data: bytes) -> None:
        if len(names_written) == fail_at:
            raise OSError(28, "No space left on device")
        names_written.append(path.name)
        real(path, data)

    monkeypatch.setattr(writer_mod, "_write_file", failing)
    res = StorageWriter(session.folder, session.events).write_now(rec)
    if fail_at < 8:  # 4 images, radar.npy, link.txt, labels.json, shot.json
        assert not res.ok and res.state is WriteState.FAILED
        assert res.path is not None and res.path.name == "0001_shot.partial"
        assert read_session(session.folder).records == []
        assert not (res.path / "shot.json").exists()
    else:
        assert res.ok
    assert (
        names_written[:5]
        == [
            "cam_a_0.png",
            "cam_a_1.png",
            "cam_b_0.png",
            "cam_b_1.png",
            "radar.npy",
        ][: min(fail_at, 5)]
    )
    assert session.allocate_record("shot") == 2


def test_example_record_with_nan_and_bad_n_is_kept(session: Session) -> None:
    """F1 probe p1: NaN in a JSON field and radar n = 7199: the record is finished."""
    nan = read_record(EXAMPLE / "records/0001_shot", load_images=True)
    nan.number = session.allocate_record("shot")
    nan.cameras["a"].frames[0].frame_delay_ms = float("nan")
    nan.checks["results"][0]["value"] = float("inf")
    bad_n = read_record(EXAMPLE / "records/0001_shot", load_images=True)
    bad_n.number = session.allocate_record("shot")
    rows = bad_n.radar.n
    bad_n.radar.n = rows - 1
    w = StorageWriter(session.folder, session.events)
    first, second = w.write_now(nan), w.write_now(bad_n)
    assert first.ok and first.warnings == ()  # NaN is not a problem: null in the JSON
    data = json.loads((first.path / "shot.json").read_text(encoding="utf-8"))
    assert data["cameras"]["a"]["frames"][0]["frame_delay_ms"] is None
    assert data["checks"]["results"][0]["value"] is None
    assert second.ok and len(second.warnings) == 1 and f"n = {rows - 1}" in second.warnings[0]
    back = read_shot(second.path)
    assert back.radar.n == rows and back.radar.samples.shape == (rows, 2)
    # The storage writer writes the record files. The analysis result files come later, as a
    # task of the writer after the rename (format section 12.1). Each pattern must match a file
    # of the example, so that the comparison does not leave out a file without a reason.
    example = sorted(p.name for p in (EXAMPLE / "records/0001_shot").iterdir())
    for pattern in ANALYSIS_FILE_PATTERNS:
        assert fnmatch.filter(example, pattern), pattern
    record_files = [
        n for n in example if not any(fnmatch.fnmatch(n, p) for p in ANALYSIS_FILE_PATTERNS)
    ]
    assert sorted(p.name for p in second.path.iterdir()) == record_files


def test_payload_is_written_before_a_bad_main_json(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F1: if the main JSON cannot be written, the images and radar data are on the disk."""
    rec = shot_record(session.allocate_record("shot"))
    real = writer_mod._write_file

    def no_json(path: Path, data: bytes) -> None:
        if path.name == "shot.json":
            raise OSError(28, "No space left on device")
        real(path, data)

    monkeypatch.setattr(writer_mod, "_write_file", no_json)
    res = StorageWriter(session.folder, session.events).write_now(rec)
    assert not res.ok
    assert sorted(p.name for p in res.path.iterdir()) == [
        "cam_a_0.png",
        "cam_b_0.png",
        "labels.json",
        "link.txt",
        "radar.npy",
    ]


def test_a_value_that_json_cannot_show_is_written_as_text(session: Session) -> None:
    """F1: an unknown object in the controller record does not lose the shot."""
    rec = shot_record(session.allocate_record("shot"))
    rec.controller_record = {"t": "shot", "odd": object()}
    res = StorageWriter(session.folder, session.events).write_now(rec)
    assert res.ok and len(res.warnings) == 1 and "shot.json" in res.warnings[0]
    data = json.loads((res.path / "shot.json").read_text(encoding="utf-8"))
    assert data["controller_record"]["odd"].startswith("<object object")


# ------------------------------------------------------------ rename refused (D1)


def lock_renames(monkeypatch: pytest.MonkeyPatch) -> dict[str, bool]:
    """os.rename of record folders gives PermissionError while state["locked"] is True."""
    state = {"locked": True}
    real = os.rename

    def rename(src, dst):  # noqa: ANN001
        if state["locked"] and Path(src).name.endswith(".partial"):
            raise PermissionError(13, "Access is denied (simulated WinError 5)")
        real(src, dst)

    monkeypatch.setattr(fileio.os, "rename", rename)
    return state


def test_rename_backoff_is_capped_and_has_a_budget(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, no_sleep: list[float]
) -> None:
    lock_renames(monkeypatch)
    src = tmp_path / "0001_shot.partial"
    src.mkdir()
    with pytest.raises(PermissionError):
        fileio.rename_with_retry(src, tmp_path / "0001_shot")
    assert no_sleep[:5] == [0.05, 0.1, 0.2, 0.4, 0.5]
    assert max(no_sleep) == fileio.RENAME_MAX_WAIT_S
    assert sum(no_sleep) == pytest.approx(fileio.RENAME_BUDGET_S)
    no_sleep.clear()
    with pytest.raises(PermissionError):
        fileio.rename_with_retry(src, tmp_path / "0001_shot", budget_s=0)
    assert no_sleep == []


def test_refused_rename_goes_pending_and_completes_before_the_next_item(
    session: Session, monkeypatch: pytest.MonkeyPatch, no_sleep: list[float]
) -> None:
    """P3b: a complete record whose rename is refused is not lost; it is renamed later."""
    state = lock_renames(monkeypatch)
    w = StorageWriter(session.folder, session.events).start()
    first = shot_record(session.allocate_record("shot"))
    w.submit(first)
    assert w.wait_idle(10)
    (pending,) = drain(w)
    assert pending.ok and pending.state is WriteState.RENAME_PENDING and pending.rename_pending
    assert pending.path == session.records_dir / "0001_shot.partial"
    assert (pending.path / "shot.json").exists()
    assert w.pending_renames == [pending.path]
    # A label change waits for the rename.
    changed = lb.set_field(first.labels, "club", "8i", "key", T1)
    w.submit_labels(1, "shot", changed)
    assert w.wait_idle(10)
    (deferred,) = drain(w)
    assert deferred.kind == "task" and deferred.state is WriteState.RENAME_PENDING
    state["locked"] = False
    w.submit(shot_record(session.allocate_record("shot")))
    assert w.close(10)
    results = drain(w)
    assert [(r.kind, r.number, r.state) for r in results] == [
        ("task", 1, WriteState.WRITTEN),  # the labels, before the record result
        ("shot", 1, WriteState.WRITTEN),
        ("shot", 2, WriteState.WRITTEN),
    ]
    assert results[1].path == session.records_dir / "0001_shot"
    assert read_labels(results[1].path).club == "8i"
    assert [r.number for r in read_session(session.folder).records] == [1, 2]
    events, _ = read_events(session.events_path)
    assert [e["record"] for e in events if e["type"] == "record"] == [1, 2]
    assert any(e["type"] == "error" and "refused" in e["text"] for e in events)


def test_rename_pending_is_retried_when_idle(
    session: Session, monkeypatch: pytest.MonkeyPatch, no_sleep: list[float]
) -> None:
    state = lock_renames(monkeypatch)
    monkeypatch.setattr(writer_mod, "RENAME_IDLE_RETRY_S", 0.01)
    w = StorageWriter(session.folder, session.events).start()
    w.submit(shot_record(session.allocate_record("shot")))
    assert w.wait_idle(10)
    state["locked"] = False
    deadline = time.monotonic() + 5
    while w.pending_renames and time.monotonic() < deadline:
        threading.Event().wait(0.01)  # time.sleep is patched
    assert w.pending_renames == []
    assert (session.records_dir / "0001_shot").is_dir()
    assert w.close(10)


def test_rename_still_refused_at_close_is_completed_by_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, no_sleep: list[float]
) -> None:
    """At close the record stays .partial (with its last labels); Session.open completes it."""
    s = Session.create(tmp_path, "proof", computer="PC", now=lambda: FIXED)
    state = lock_renames(monkeypatch)
    w = StorageWriter(s.folder, s.events).start()
    rec = shot_record(s.allocate_record("shot"))
    w.submit(rec)
    w.submit_labels(1, "shot", lb.toggle_report(rec.labels, "bad_capture", "key", T1))
    assert w.close(10)
    results = drain(w)
    assert [r.state for r in results] == [WriteState.RENAME_PENDING] * 3
    assert "stays 0001_shot.partial" in results[-1].warnings[-1]
    partial = s.records_dir / "0001_shot.partial"
    assert read_labels(partial).bad_capture  # the change is in the .partial folder
    s.close()
    state["locked"] = False
    again = Session.open(s.folder, now=lambda: T1)
    assert [r.number for r in read_session(again.folder).records] == [1]
    assert read_labels(again.records_dir / "0001_shot").bad_capture
    events, _ = read_events(again.events_path)
    assert events[-1] == {
        "utc": T1,
        "type": "record",
        "record": 1,
        "kind": "shot",
        "verdict": "pass",
        "recovered": True,
    }
    again.close()


# ------------------------------------------------------------ ordered small writes (D5)


def test_labels_update_applies_after_the_rename_of_its_record(session: Session) -> None:
    rec = shot_record(session.allocate_record("shot"))
    w = StorageWriter(session.folder, session.events).start()
    w.submit(rec)
    w.submit_labels(1, "shot", lb.set_field(rec.labels, "note", "toe", "browser", T1))
    w.submit_labels(2, "shot", rec.labels)  # record 2 does not exist
    assert w.close(10)
    shot, labels, missing = drain(w)
    assert shot.ok and labels.ok and labels.state is WriteState.WRITTEN
    assert labels.name == "labels.json of record 1"
    assert read_labels(shot.path).note == "toe"
    assert not missing.ok and missing.number == 2
    assert "0002_shot is not finished" in missing.error


def test_session_update_and_events_in_queue_order(session: Session) -> None:
    w = StorageWriter(session.folder, session.events).start()
    w.submit_session_update(session, players=["Ann", "Bob"])
    w.submit_event("report", T1, record=1, report="false_trigger")
    w.submit_event("state", None, record={"t": "state", "nan": float("nan")})
    w.submit_session_update(session, end_utc="x")  # refused by Session.update
    with pytest.raises(ValueError):
        w.submit_event("no-such-type")
    assert w.close(10)
    update, report, state, bad = drain(w)
    assert update.ok and update.value.players == ["Ann", "Bob"]
    assert update.name == "session.json (players)"
    assert report.ok and state.ok
    assert not bad.ok and "session.json (end_utc)" in bad.error
    events, _ = read_events(session.events_path)
    assert events[-2] == {"utc": T1, "type": "report", "record": 1, "report": "false_trigger"}
    assert events[-1]["record"] == {"t": "state", "nan": None}
    assert json.loads(session.folder.joinpath("session.json").read_text("utf-8"))["players"] == [
        "Ann",
        "Bob",
    ]


def test_submit_task_runs_in_order_and_reports(session: Session) -> None:
    """The same behaviour as the copy of the core branch (merge check)."""
    seen: list[bool] = []
    w = StorageWriter(session.folder, session.events).start()
    w.submit(shot_record(session.allocate_record("shot")))
    w.submit_task(lambda: seen.append((session.records_dir / "0001_shot").is_dir()), name="c")

    def fail() -> None:
        raise OSError("disk full")

    w.submit_task(fail, name="labels.json of record 3")
    assert w.close(10)
    results = drain(w)
    assert [(r.kind, r.ok) for r in results] == [("shot", True), ("task", True), ("task", False)]
    assert seen == [True]
    assert results[2].error == "task labels.json of record 3: OSError: disk full"
    with pytest.raises(RuntimeError):
        w.submit_task(lambda: None, name="late")


def test_writer_events_without_event_log(tmp_path: Path) -> None:
    w = StorageWriter(tmp_path)
    with pytest.raises(RuntimeError):
        w.submit_event("report", None, record=1, report="bad_capture")
    with pytest.raises(ValueError):
        w.submit_labels(1, "orphan", lb.Labels())


def test_non_ascii_data_root(tmp_path: Path) -> None:
    """P9: a data root with letters outside ASCII."""
    s = Session.create(tmp_path / "José Müller 日本", "Café été", computer="PC", now=lambda: FIXED)
    res = StorageWriter(s.folder, s.events).write_now(shot_record(s.allocate_record("shot")))
    assert res.ok
    rec = read_shot(res.path, load_images=True)
    assert isinstance(rec.cameras["a"].frames[0].image, np.ndarray)
    assert rec.cameras["a"].frames[0].image.shape == (40, 64)
    s.close()
