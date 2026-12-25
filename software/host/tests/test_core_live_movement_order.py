"""The sequence of the movement check and of the live analysis (issue #411, owner decision): a
shot record goes to the live analysis only when its movement check is settled and its
``movement.json`` is on the disk, or at a time limit."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from core_rig import FakeWriter, Rig, ball_image

from flopshot.analysis.calibration import MovementStatus
from flopshot.calibration.movement import MovementCheckResult
from flopshot.core import calibration as core_calibration
from flopshot.core import core as core_module
from flopshot.core import outputs as out
from flopshot.core.analysis import LiveAnalysis, LiveSummary, LiveWrite, task_name
from flopshot.core.calibration import TAG_CAL_SHOT_MOVE, TAG_CAL_SOLVE
from flopshot.core.config import CoreConfig
from flopshot.core.core import LIVE_MOVEMENT_WAIT_S
from flopshot.core.jobs import JobDone, JobRunner
from flopshot.storage import writer as writer_mod
from flopshot.storage.model import AppInfo
from flopshot.storage.writer import StorageWriter, WriteResult
from flopshot.synth.arrangement import Arrangement, place
from flopshot.synth.calibration import synthetic_session_calibration

SC_ID = "sc-2026-12-24-1"


class NotingAnalysis(LiveAnalysis):
    """A live analysis without a thread. ``given``: each record and the movement value that is
    on the disk when the analysis gets the record (None: no file)."""

    def __init__(self, rig: Rig) -> None:
        super().__init__(
            rig.session.folder,
            app=AppInfo.current(),
            submit_write=lambda fn, *, name: rig.core._writer.submit_task(fn, name=name),
            put=rig.core.put,
        )
        self.given: list[tuple[int, str | None]] = []
        self.refuse = False
        self.write_result = False

    def submit(self, number: int, record_dir: Path) -> tuple[bool, str | None]:
        if self.refuse:
            return False, f"record {number}: refused (test)"
        assert record_dir.is_dir() and not record_dir.name.endswith(".partial")
        path = record_dir / "movement.json"
        self.given.append((number, json.loads(path.read_text())["movement"]) if path.is_file()
                          else (number, None))  # fmt: skip
        if self.write_result:
            value = LiveWrite(
                number, record_dir, 1, record_dir / "analysis.json",
                LiveSummary("ok", {}, None, 1, None),
            )  # fmt: skip
            self._submit_write(lambda: value, name=task_name(number))
        return True, None


def _calibrated(rig: Rig, sc_id: str = SC_ID) -> None:
    """The core has a session calibration with a reference (no solver)."""
    p = place(Arrangement(0.25, "toed"), 0.60)
    mgr = rig.core.calibration
    mgr.session_calibration = synthetic_session_calibration(
        p.geometry, p.rig, session_calibration_id=sc_id
    )
    mgr.reference_images = {c: np.zeros((8, 16), np.uint8) for c in ("a", "b")}


@pytest.fixture
def moved(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """The answer of the movement check (``value``), or an exception (``error``)."""
    answer: dict[str, Any] = {"value": "moved", "error": None}

    def check(_refs: Any, _cur: Any, *, session_calibration_id: str, **_k: Any) -> Any:
        if answer["error"] is not None:
            raise answer["error"]
        status = MovementStatus(answer["value"], session_calibration_id=session_calibration_id)
        return MovementCheckResult(status, {}, {}, {})

    monkeypatch.setattr(core_calibration, "check_movement", check)
    return answer


def _rig(tmp_path: Path, calibrated: bool = True, config: CoreConfig | None = None) -> Rig:
    rig = Rig(tmp_path, config=config or CoreConfig())
    rig.core.analysis = NotingAnalysis(rig)
    rig.ready()
    if calibrated:
        _calibrated(rig)
    return rig


def _given(rig: Rig) -> list[tuple[int, str | None]]:
    assert isinstance(rig.core.analysis, NotingAnalysis)
    return rig.core.analysis.given


def _shot(rig: Rig, number: int, t: float) -> None:
    """The record is complete in the core: it is in the queue of the writer, and its movement
    check is in the queue of the job runner."""
    for c in ("a", "b"):
        rig.frame(c, t + 0.035, image=ball_image())  # type: ignore[arg-type]
    rig.feed(rig.lines(number, t), at_s=t + 0.2)
    assert [r.number for r in rig.writer.records][-1] == number


def _write(rig: Rig) -> list[WriteResult]:
    """The writer does its queue; the core gets the results. No calibration job runs."""
    results = rig.writer.flush()
    for r in results:
        rig.core.handle(r)
    return results


def _check(rig: Rig) -> None:
    """The movement checks run; the core gets their results."""
    for done in rig.calibration_jobs.run():
        rig.core.handle(done)


def _limit_warnings(rig: Rig) -> list[str]:
    return [m for m in rig.messages("warning") if "movement check of the unit did not end" in m]


def test_the_first_shot_after_a_movement_waits_for_its_movement_json(
    tmp_path: Path, moved: dict[str, Any]
) -> None:
    rig = _rig(tmp_path)
    _shot(rig, 1, 5.0)
    assert rig.core.calibration.movement_pending(1)
    _write(rig)  # the record is WRITTEN before its movement check ended
    assert _given(rig) == []
    assert rig.core._live_open == {1}  # it waits: not refused, not lost
    assert not rig.of(out.AnalysisWritten)
    _check(rig)  # the write of movement.json is in the queue of the writer
    assert _given(rig) == [] and rig.core.calibration.movement_pending(1)
    _write(rig)
    assert _given(rig) == [(1, "moved")]
    assert not rig.core.calibration.movement_pending(1)
    # The next shot has the latched value: its file is written directly after its record.
    _shot(rig, 2, 10.0)
    assert rig.calibration_jobs.queued == []
    _write(rig)
    assert _given(rig) == [(1, "moved"), (2, "moved")]
    assert _limit_warnings(rig) == [] and rig.core._live_held == {}


def test_a_session_without_a_session_calibration_does_not_wait(tmp_path: Path) -> None:
    rig = _rig(tmp_path, calibrated=False)
    _shot(rig, 1, 5.0)
    assert not rig.core.calibration.movement_pending(1)
    _write(rig)
    assert _given(rig) == [(1, None)]


@pytest.mark.parametrize("rename", ["waits", "at once"])
def test_a_movement_json_before_the_written_record_gives_no_wait(
    tmp_path: Path, moved: dict[str, Any], monkeypatch: pytest.MonkeyPatch, rename: str
) -> None:
    """The movement check ends before the record is WRITTEN. ``waits``: Windows refuses the
    rename of the record folder: ``movement.json`` goes into the ``.partial`` folder and is in
    the final folder after the rename, when the analysis gets the record."""
    rig = _rig(tmp_path)
    if rename == "waits":

        def refuse(*_a: Any, **_k: Any) -> None:
            raise PermissionError("an antivirus has a file open")

        monkeypatch.setattr(writer_mod, "rename_with_retry", refuse)
    _shot(rig, 1, 5.0)
    _check(rig)
    results = _write(rig)
    if rename == "waits":
        assert "shot" in [r.kind for r in results]
        assert not rig.core.calibration.movement_pending(1)
        assert _given(rig) == []  # not WRITTEN yet
        assert (rig.session.records_dir / "0001_shot.partial" / "movement.json").is_file()
        monkeypatch.undo()
        late: list[WriteResult] = []
        rig.writer.real._on_result = late.append
        rig.writer.real._retry_renames(0.0)
        for r in late:
            rig.core.handle(r)
        assert rig.core._live_held == {}
    assert _given(rig) == [(1, "moved")]


def test_at_the_time_limit_the_analysis_gets_the_record_with_a_warning(
    tmp_path: Path, moved: dict[str, Any]
) -> None:
    rig = _rig(tmp_path)
    _shot(rig, 1, 5.0)
    _write(rig)
    rig.at(5.2 + LIVE_MOVEMENT_WAIT_S - 0.01)
    assert _given(rig) == [] and _limit_warnings(rig) == []
    rig.at(5.2 + LIVE_MOVEMENT_WAIT_S)
    assert _given(rig) == [(1, None)]
    assert len(_limit_warnings(rig)) == 1 and "record 1:" in _limit_warnings(rig)[0]
    # The late file is written, and the analysis does not get the record again.
    _check(rig)
    _write(rig)
    rig.at(20.0)
    assert _given(rig) == [(1, None)]
    assert (rig.session.records_dir / "0001_shot" / "movement.json").is_file()


def test_a_failed_movement_check_ends_the_wait(tmp_path: Path, moved: dict[str, Any]) -> None:
    rig = _rig(tmp_path)
    moved["error"] = RuntimeError("no check (test)")
    _shot(rig, 1, 5.0)
    _write(rig)
    assert _given(rig) == []
    _check(rig)
    assert _given(rig) == [(1, None)] and _limit_warnings(rig) == []


def test_a_failed_write_of_movement_json_ends_the_wait(
    tmp_path: Path, moved: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = _rig(tmp_path)

    def full(*_a: Any, **_k: Any) -> None:
        raise OSError("the disk is full (test)")

    monkeypatch.setattr(core_calibration, "save_record_movement", full)
    _shot(rig, 1, 5.0)
    _write(rig)
    _check(rig)
    assert _given(rig) == []
    _write(rig)
    assert _given(rig) == [(1, None)]
    assert any("movement.json of record 1" in m for m in rig.messages("error"))


def test_a_closed_writer_ends_the_wait(tmp_path: Path, moved: dict[str, Any]) -> None:
    rig = _rig(tmp_path)
    _shot(rig, 1, 5.0)
    _write(rig)
    rig.writer.closed = True
    _check(rig)
    assert _given(rig) == [(1, None)] and not rig.core.calibration.movement_pending(1)


def test_a_check_of_the_earlier_reference_ends_the_wait(
    tmp_path: Path, moved: dict[str, Any]
) -> None:
    rig = _rig(tmp_path)
    _shot(rig, 1, 5.0)
    _write(rig)
    _calibrated(rig, "sc-2026-12-24-2")
    _check(rig)
    assert _given(rig) == [(1, None)] and _limit_warnings(rig) == []


def test_a_new_session_calibration_ends_the_wait_for_the_earlier_checks(
    tmp_path: Path, moved: dict[str, Any]
) -> None:
    """The solve result comes before the result of the check: the core does not wait for the
    check, because its result is not used."""
    rig = _rig(tmp_path)
    _shot(rig, 1, 5.0)
    _write(rig)
    p = place(Arrangement(0.25, "toed"), 0.60)
    new = synthetic_session_calibration(p.geometry, p.rig, session_calibration_id="sc-new")

    class Solve:
        calibration = new
        reference_images: dict[str, Any] = {}

        def result_fields(self, _fdef: Any) -> dict[str, Any]:
            return {}

    mgr = rig.core.calibration
    rig.core.handle(JobDone(TAG_CAL_SOLVE, (mgr._state_epoch, 2, (Solve(), 2, None, {}, None))))
    assert _given(rig) == [(1, None)]
    _check(rig)  # the late result is dropped
    _write(rig)
    assert _given(rig) == [(1, None)]
    assert not (rig.session.records_dir / "0001_shot" / "movement.json").exists()
    assert mgr.movement_status.movement == "not_moved"


def test_a_record_that_is_not_written_does_not_wait(tmp_path: Path, moved: dict[str, Any]) -> None:
    rig = _rig(tmp_path)
    _shot(rig, 1, 5.0)
    rig.writer.queue.clear()
    rig.core.handle(WriteResult("shot", 1, False, None, "the disk is full (test)", 0.1))
    assert rig.core._live_held == {} and rig.core._live_open == set()
    _check(rig)
    _write(rig)
    assert _given(rig) == [] and not rig.core.calibration.movement_pending(1)


def test_many_shots_keep_their_sequence(tmp_path: Path, moved: dict[str, Any]) -> None:
    """Three shots wait. The checks end in another sequence, and the analysis still gets the
    records in the sequence of their writes."""
    rig = _rig(tmp_path)
    moved["value"] = "not_moved"
    for n in (1, 2, 3):
        _shot(rig, n, 5.0 + 0.6 * n)
        _write(rig)
    done = {d.data["number"]: d for d in rig.calibration_jobs.run() if d.tag == TAG_CAL_SHOT_MOVE}
    assert set(done) == {1, 2, 3}
    rig.core.handle(done[2])
    _write(rig)
    assert _given(rig) == [] and list(rig.core._live_held) == [1, 2, 3]
    rig.core.handle(done[1])
    _write(rig)
    assert _given(rig) == [(1, "not_moved"), (2, "not_moved")]
    rig.core.handle(done[3])
    _write(rig)
    assert [n for n, _ in _given(rig)] == [1, 2, 3]


def test_a_record_without_a_check_waits_behind_an_earlier_record(
    tmp_path: Path, moved: dict[str, Any]
) -> None:
    rig = _rig(tmp_path)
    _shot(rig, 1, 5.0)
    _write(rig)
    rig.core.calibration.reference_images = {}  # no check for the next record
    _shot(rig, 2, 6.0)
    _write(rig)
    assert not rig.core.calibration.movement_pending(2) and _given(rig) == []
    rig.at(5.2 + LIVE_MOVEMENT_WAIT_S)  # the limit of record 1 only
    assert _given(rig) == [(1, None), (2, None)]
    assert len(_limit_warnings(rig)) == 1


def test_a_record_that_the_analysis_refuses_after_the_wait_goes_to_the_output(
    tmp_path: Path, moved: dict[str, Any]
) -> None:
    rig = _rig(tmp_path)
    given: list[int] = []

    class Output:
        def __call__(self, _record: Any) -> None:
            pass

        def on_analysis_written(self, record: Any, _folder: Path) -> None:
            given.append(record.number)

    rig.core.opengolfsim = Output()  # type: ignore[assignment]
    _shot(rig, 1, 5.0)
    _write(rig)
    assert given == []
    assert isinstance(rig.core.analysis, NotingAnalysis)
    rig.core.analysis.refuse = True
    _check(rig)
    _write(rig)
    assert given == [1] and rig.core._live_open == set()
    (event,) = rig.of(out.AnalysisWritten)
    assert not event.ok and event.text == "record 1: refused (test)"


# ---------------------------------------------------------------- the session end


def _threads_rig(tmp_path: Path, limit_s: float = 10.0) -> tuple[Rig, StorageWriter, JobRunner]:
    """The real storage writer and the real job runner of the calibration."""
    rig = _rig(tmp_path, config=CoreConfig(live_analysis_close_s=limit_s))
    # Real time for the time limit of the wait.
    start, t0 = rig.clock.now_ns(), time.monotonic_ns()
    offset = [0]
    rig.clock.now_ns = lambda: start + offset[0] + time.monotonic_ns() - t0  # type: ignore[method-assign]
    rig.clock.set_ns = lambda ns: offset.__setitem__(  # type: ignore[method-assign]
        0, ns - start - (time.monotonic_ns() - t0)
    )
    writer = StorageWriter(rig.session.folder, rig.session.events, on_result=rig.core.put)
    writer.start()
    fake = rig.writer
    assert isinstance(fake, FakeWriter)

    class Both:
        """The rig reads the records from the fake writer; the real writer writes them."""

        def submit(self, item: Any) -> None:
            fake.items.append(item)
            writer.submit(item)

        def __getattr__(self, name: str) -> Any:
            return getattr(writer, name)

    rig.core._writer = Both()  # type: ignore[assignment]
    jobs = JobRunner(rig.core.put, "test-calibration-jobs")
    rig.core._calibration_jobs = jobs
    rig.core._link = None  # no grace time at the end
    assert isinstance(rig.core.analysis, NotingAnalysis)
    rig.core.analysis.write_result = True
    return rig, writer, jobs


def test_the_session_end_waits_for_the_movement_check_of_the_last_shot(
    tmp_path: Path, moved: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    rig, writer, jobs = _threads_rig(tmp_path)
    ending = threading.Event()
    real_finish = rig.core._finish_live_analysis
    real_check = core_calibration.check_movement

    def check(*a: Any, **k: Any) -> Any:
        ending.wait(10.0)
        time.sleep(0.2)
        return real_check(*a, **k)

    def finish(limit_s: float) -> None:
        ending.set()
        real_finish(limit_s)

    monkeypatch.setattr(core_calibration, "check_movement", check)
    rig.core._finish_live_analysis = finish  # type: ignore[method-assign]
    try:
        _shot(rig, 1, 5.0)
        rig.core.end_session()
    finally:
        ending.set()
        writer.close(10.0)
        jobs.close(10.0)
    assert _given(rig) == [(1, "moved")]
    (event,) = rig.of(out.AnalysisWritten)
    assert event.ok and event.number == 1
    assert not any("have no live analysis result" in m for m in rig.messages("warning"))


@pytest.mark.parametrize("limit_s", [10.0, 0.2])
def test_a_check_that_does_not_end_does_not_stop_the_session_end(
    tmp_path: Path, moved: dict[str, Any], monkeypatch: pytest.MonkeyPatch, limit_s: float
) -> None:
    """The wait of the record ends at its limit, and the record gets its live result. When the
    time of the session end is shorter, the warning of the session end names the record."""
    rig, writer, jobs = _threads_rig(tmp_path, limit_s)
    release = threading.Event()
    monkeypatch.setattr(core_module, "LIVE_MOVEMENT_WAIT_S", 0.5)
    monkeypatch.setattr(
        core_calibration, "check_movement", lambda *_a, **_k: release.wait(20.0) and None
    )
    # The close of the job runner waits for the check in work: not a part of this test.
    monkeypatch.setattr(jobs, "close", lambda _timeout=None: None)
    try:
        _shot(rig, 1, 5.0)
        assert writer.wait_idle(10.0)
        rig.core.end_session()
    finally:
        release.set()
        writer.close(10.0)
        monkeypatch.undo()
        jobs.close(10.0)
    lost = [m for m in rig.messages("warning") if "have no live analysis result (records 1)" in m]
    if limit_s > 1.0:
        assert _given(rig) == [(1, None)] and lost == []
        assert len(_limit_warnings(rig)) == 1
        assert [e.ok for e in rig.of(out.AnalysisWritten)] == [True]
    else:
        assert _given(rig) == [] and len(lost) == 1
    assert rig.core._live_held == {}
