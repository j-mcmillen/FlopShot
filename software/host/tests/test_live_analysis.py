"""Tests of the live analysis of the capture app (task V5-T1, issue #90; core/analysis.py)."""

from __future__ import annotations

import copy
import glob
import json
import shutil
import threading
import time
from pathlib import Path
from typing import Any

import pytest
from core_rig import Rig, ball_image
from helpers import EXAMPLE
from test_opengolfsim_integration import _StubServer

from flopshot.analysis import cli as analyse_cli
from flopshot.core import analysis as live
from flopshot.core import outputs as out
from flopshot.core.analysis import (
    LiveAnalysis,
    LiveFailed,
    LiveMessage,
    LiveSummary,
    LiveWrite,
    summary_of,
    task_name,
    task_number,
)
from flopshot.core.config import CoreConfig
from flopshot.core.core import Core
from flopshot.core.jobs import JobDone
from flopshot.output import MPS_PER_MPH, OpenGolfSimBridge, OpenGolfSimConfig
from flopshot.runner import cli
from flopshot.storage.disk import DiskLevel, DiskStatus
from flopshot.storage.model import AppInfo
from flopshot.storage.reader import read_session
from flopshot.storage.results import check_analysis_object
from flopshot.storage.session import Session
from flopshot.storage.writer import StorageWriter, WriteResult, WriteState
from flopshot.synth.cli import main as synth_main
from flopshot.synth.sets import DEFAULT_PROFILE

APP = AppInfo.current()


#: The object ``club`` (issue #689) of a shot without a club track.
CLUB = {
    "attack_angle_deg": {
        "value": None,
        "status": "none",
        "method": None,
        "confidence": None,
        "uncertainty": None,
    },
    "height_at_impact_mm": {
        "value": None,
        "status": "none",
        "method": None,
        "confidence": None,
        "uncertainty": None,
    },
    "contact": None,
    "points": 0,
    "reason": "no_club_track",
}


def _example() -> dict[str, Any]:
    """The example ``analysis.json`` with the origin ``"live"`` and with an object ``club``."""
    obj = json.loads(
        (EXAMPLE / "records" / "0001_shot" / "analysis.json").read_text(encoding="utf-8")
    )
    obj["origin"] = "live"
    obj["club"] = copy.deepcopy(CLUB)
    return obj


def _build_from_example(number: int) -> Any:
    def build(run: int) -> dict[str, Any]:
        obj = copy.deepcopy(_example())
        obj["run"] = run
        obj["record"] = number
        return obj

    return build


class Collect:
    """A ``submit_write`` that keeps the tasks and a ``put`` that keeps the messages."""

    def __init__(self, run_tasks: bool = False) -> None:
        self.tasks: list[tuple[str, Any]] = []
        self.messages: list[LiveMessage] = []
        self.values: list[Any] = []
        self.run_tasks = run_tasks
        self.closed = False
        self._lock = threading.Lock()

    def submit_write(self, fn: Any, *, name: str) -> None:
        if self.closed:
            raise RuntimeError("the storage writer is closed")
        with self._lock:
            self.tasks.append((name, fn))
        if self.run_tasks:
            self.values.append(fn())

    def put(self, item: object) -> None:
        if isinstance(item, LiveMessage):
            self.messages.append(item)

    def wait_tasks(self, n: int, timeout: float = 10.0) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            with self._lock:
                if len(self.tasks) >= n:
                    return
            time.sleep(0.01)
        pytest.fail(f"{n} writer tasks did not come in {timeout} s")


def _analysis(tmp_path: Path, collect: Collect, **kwargs: Any) -> LiveAnalysis:
    return LiveAnalysis(
        tmp_path,
        app=APP,
        submit_write=collect.submit_write,
        put=collect.put,
        detector_factory=lambda: None,
        **kwargs,
    )


# ---------------------------------------------------------------- the parts


def test_the_task_name_gives_the_record_number_and_other_names_give_none() -> None:
    assert task_number(task_name(17)) == 17
    assert task_number("labels.json of record 17") is None
    assert task_number(None) is None
    assert task_number("analysis.json of record x") is None


def test_the_summary_line_gives_each_value_with_its_status() -> None:
    summary = summary_of(_example())
    assert summary.result in ("ok", "partial")
    text = summary.text()
    assert text.startswith(f"{summary.result}: ball ")
    failed = LiveSummary("failed", {}, "no ball", None, None)
    assert failed.text() == "failed: no ball"
    shot = {
        "ball_speed_mps": {"value": 60.0, "status": "measured", "method": "stereo"},
        "vla_deg": {"value": 12.0, "status": "estimated", "method": "radius"},
        "hla_deg": {"value": None, "status": "none", "method": None},
    }
    assert LiveSummary("partial", shot, None, 5, None).text() == (
        "partial: ball 60.0 m/s, VLA 12.0 deg (estimated)"
    )


def test_submit_never_waits_and_the_records_go_in_sequence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    collect = Collect()
    order: list[int] = []

    def slow(_session: Any, record_dir: Path, _record: Any) -> Any:
        time.sleep(0.2)
        order.append(int(record_dir.name[:4]))
        return _build_from_example(order[-1])

    analysis = _analysis(tmp_path, collect, analyse=slow)
    analysis._session = lambda: object()  # type: ignore[method-assign,assignment,return-value]
    monkeypatch.setattr(live, "read_shot", lambda _d: object())
    try:
        start = time.perf_counter()
        for n in (1, 2, 3):
            accepted, text = analysis.submit(n, tmp_path / f"{n:04d}_shot")
            assert accepted and text is None
        assert time.perf_counter() - start < 0.1  # the core never waits
        collect.wait_tasks(3)
    finally:
        assert analysis.close(5.0) == 0
    assert order == [1, 2, 3]
    assert [name for name, _ in collect.tasks] == [task_name(n) for n in (1, 2, 3)]


def test_a_long_queue_gives_one_warning_and_the_limit_refuses_a_record(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    collect = Collect()
    gate = threading.Event()

    def blocked(_session: Any, record_dir: Path, _record: Any) -> Any:
        gate.wait(10.0)
        return _build_from_example(int(record_dir.name[:4]))

    analysis = _analysis(tmp_path, collect, analyse=blocked, max_queue=3, warn_at=2)
    analysis._session = lambda: object()  # type: ignore[method-assign,assignment,return-value]
    monkeypatch.setattr(live, "read_shot", lambda _d: object())
    try:
        assert analysis.submit(1, tmp_path / "0001_shot") == (True, None)
        accepted, text = analysis.submit(2, tmp_path / "0002_shot")
        assert accepted and text is not None and "2 shot records wait" in text
        assert analysis.submit(3, tmp_path / "0003_shot") == (True, None)  # one warning only
        accepted, text = analysis.submit(4, tmp_path / "0004_shot")
        assert not accepted and text is not None
        assert "record 4: no live analysis" in text and "limit 3" in text
        assert "flopshot-analyse" in text
        gate.set()
        collect.wait_tasks(3)
    finally:
        gate.set()
        assert analysis.close(5.0) == 0
    assert analysis.waiting == 0


def test_close_waits_at_most_its_time_and_gives_the_records_that_did_not_end(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    collect = Collect()
    gate = threading.Event()

    def blocked(_session: Any, record_dir: Path, _record: Any) -> Any:
        gate.wait(10.0)
        return _build_from_example(int(record_dir.name[:4]))

    analysis = _analysis(tmp_path, collect, analyse=blocked)
    analysis._session = lambda: object()  # type: ignore[method-assign,assignment,return-value]
    monkeypatch.setattr(live, "read_shot", lambda _d: object())
    try:
        for n in (1, 2, 3):
            analysis.submit(n, tmp_path / f"{n:04d}_shot")
        start = time.perf_counter()
        left = analysis.close(0.2)
        assert time.perf_counter() - start < 1.0
        assert left == 3  # one in work, two in the queue
        # After close: no new job.
        accepted, text = analysis.submit(4, tmp_path / "0004_shot")
        assert not accepted and text is not None and "the session ends" in text
        # The writer closes; the job in work ends later and gives no file and no exception.
        collect.closed = True
        gate.set()
        analysis._thread.join(5.0)
        assert not analysis._thread.is_alive()  # the stop marker went back: the thread ends
        assert collect.tasks == []
    finally:
        gate.set()


def test_close_without_a_job_does_not_wait(tmp_path: Path) -> None:
    analysis = _analysis(tmp_path, Collect())
    start = time.perf_counter()
    assert analysis.close(5.0) == 0
    assert time.perf_counter() - start < 0.1


def test_a_record_that_cannot_be_read_gets_a_failed_live_result(tmp_path: Path) -> None:
    session = Session.create(tmp_path, "broken", now=lambda: "2026-12-11T20:00:00.000Z")
    try:
        record_dir = session.records_dir / "0001_shot"
        record_dir.mkdir(parents=True)
        (record_dir / "shot.json").write_text("{ not json", encoding="utf-8")
        collect = Collect(run_tasks=True)
        analysis = LiveAnalysis(
            session.folder, app=APP, submit_write=collect.submit_write, put=collect.put
        )
        assert analysis.submit(1, record_dir)[0]
        collect.wait_tasks(1)
        assert analysis.close(10.0) == 0
    finally:
        session.close()
    (value,) = collect.values
    assert isinstance(value, LiveWrite) and value.run == 1
    assert value.path == record_dir / "analysis.json"
    obj = json.loads(value.path.read_text(encoding="utf-8"))
    assert check_analysis_object(obj) == []
    assert obj["origin"] == "live" and obj["result"] == "failed"
    assert "cannot be read" in obj["error"]
    assert value.summary.result == "failed"


# ---------------------------------------------------------------- the core


class FakeBridge:
    """The calls of the core to the OpenGolfSim output. ``on_analysis_written`` notes if
    ``analysis.json`` was on the disk at the call (the owner decision)."""

    def __init__(self) -> None:
        self.records: list[int] = []
        self.written: list[tuple[int, bool]] = []

    def __call__(self, record: Any) -> None:
        self.records.append(record.number)

    def on_analysis_written(self, record: Any, record_dir: Path) -> bool:
        self.written.append((record.number, (Path(record_dir) / "analysis.json").is_file()))
        return True

    def set_device_status(self, _decision: Any) -> None:
        pass

    def set_played(self, _played: bool) -> None:
        pass

    def flush(self, _timeout_s: float = 2.0) -> bool:
        return True

    def close(self) -> None:
        pass


def _shot_written(rig: Rig) -> WriteResult:
    (result,) = [r for r in rig.writer.flush() if r.kind == "shot"]
    assert result.ok and result.state is WriteState.WRITTEN
    return result


def _wait_queue(rig: Rig, n: int, timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if sum(1 for i in rig.writer.queue if isinstance(i, tuple)) >= n:
            return
        time.sleep(0.01)
    pytest.fail("the live analysis gave no writer task")


def _live_rig(tmp_path: Path, analyse: Any, config: CoreConfig | None = None) -> Rig:
    rig = Rig(tmp_path, config=config or CoreConfig())
    rig.core.analysis = LiveAnalysis(
        rig.session.folder,
        app=APP,
        submit_write=rig.writer.submit_task,
        put=rig.core.put,
        detector_factory=lambda: None,
        analyse=analyse,
    )
    rig.core.opengolfsim = FakeBridge()  # type: ignore[assignment]
    return rig


def _one_shot(rig: Rig) -> None:
    rig.ready()
    rig.frame("a", 5.0 + 0.035, image=ball_image())
    rig.frame("b", 5.0 + 0.035, image=ball_image())
    rig.feed(rig.lines(1, 5.0), at_s=5.2)


def test_the_output_gets_the_record_only_when_its_analysis_json_is_on_the_disk(
    tmp_path: Path,
) -> None:
    rig = _live_rig(tmp_path, lambda _s, d, _r: _build_from_example(int(d.name[:4])))
    bridge = rig.core.opengolfsim
    assert isinstance(bridge, FakeBridge)
    try:
        _one_shot(rig)
        assert bridge.records == [1]
        rig.core.handle(_shot_written(rig))
        # The record is written, the analysis runs: the output has no result yet.
        assert bridge.written == []
        _wait_queue(rig, 1)
        assert bridge.written == []
        for result in rig.writer.flush():
            rig.core.handle(result)
        assert bridge.written == [(1, True)]
        (event,) = [e for e in rig.events if isinstance(e, out.AnalysisWritten)]
        assert event.number == 1 and event.ok and event.file == "analysis.json"
        assert event.result == _example()["result"]
        assert event.shot == _example()["shot"]
        assert event.cameras_used == tuple(_example()["cameras_used"])  # issue #91
        assert event.club == CLUB  # issue #689
        flags = [f["name"] for f in _example()["quality"]["flags"]]
        assert event.flags == tuple(flags) and event.path_reason is None  # issue #627
        assert event.text.startswith("record 1 analysis (analysis.json): ")
        messages = [e for e in rig.events if isinstance(e, out.Message) and e.source == "analysis"]
        assert [m.text for m in messages] == [event.text]
        obj = json.loads(
            (rig.session.records_dir / "0001_shot" / "analysis.json").read_text("utf-8")
        )
        assert obj["origin"] == "live" and obj["run"] == 1
    finally:
        rig.core.end_session()


def test_a_shot_with_a_lost_radar_record_goes_from_its_live_result_to_the_simulator(
    tmp_path: Path,
) -> None:
    """Issue #432, the path of the app: the lines of the simulated controller without one
    ``radar`` line, the storage writer, ``analysis.json`` and ``on_analysis_written``."""
    server = _StubServer().start()
    rig = _live_rig(tmp_path, lambda _s, d, _r: _build_from_example(int(d.name[:4])))
    bridge = OpenGolfSimBridge(
        OpenGolfSimConfig(enabled=True, host="127.0.0.1", port=server.port, timeout_s=1.0)
    )
    rig.core.opengolfsim = bridge
    try:
        rig.ready()
        rig.frame("a", 5.0 + 0.035, image=ball_image())
        rig.frame("b", 5.0 + 0.035, image=ball_image())
        lines = rig.lines(1, 5.0)
        lost = [i for i, line in enumerate(lines) if '"t":"radar"' in line][2]
        rig.feed(lines[:lost] + lines[lost + 1 :], at_s=5.2)
        rig.at(10.0)  # the wait for the lost line ends
        written = _shot_written(rig)
        assert written.verdict == "fail"
        rig.core.handle(written)
        assert server.shots() == []  # no result yet
        _wait_queue(rig, 1)
        for result in rig.writer.flush():
            rig.core.handle(result)
        (shot,) = server.wait_shots(1)
        speed = _example()["shot"]["ball_speed_mps"]["value"]
        assert shot["shot"]["ballSpeed"] == pytest.approx(speed / MPS_PER_MPH)
        assert bridge.flush(2.0)
        text = bridge.snapshot().text
        assert text.startswith("OpenGolfSim record 1: sent") and "radar_data" in text
    finally:
        rig.core.end_session()
        bridge.close()
        server.close()


def test_a_result_that_cannot_be_written_is_told_and_the_output_tells_no_result(
    tmp_path: Path,
) -> None:
    def bad_build(_s: Any, _d: Path, _r: Any) -> Any:
        def build(run: int) -> dict[str, Any]:
            obj = _build_from_example(1)(run)
            obj["shot"]["ball_speed_mps"]["status"] = "great"  # the check refuses it
            return obj

        return build

    rig = _live_rig(tmp_path, bad_build)
    bridge = rig.core.opengolfsim
    assert isinstance(bridge, FakeBridge)
    try:
        _one_shot(rig)
        rig.core.handle(_shot_written(rig))
        _wait_queue(rig, 1)
        for result in rig.writer.flush():
            rig.core.handle(result)
        (event,) = [e for e in rig.events if isinstance(e, out.AnalysisWritten)]
        assert not event.ok and event.file is None
        assert "the live analysis result was not written" in event.text
        assert any(
            isinstance(e, out.Message) and e.level == "warning" and e.source == "analysis"
            for e in rig.events
        )
        # The output gets the record: it reads no analysis.json and tells the reason.
        assert bridge.written == [(1, False)]
    finally:
        rig.core.end_session()


def test_without_the_live_analysis_the_output_gets_the_record_at_its_write(
    tmp_path: Path,
) -> None:
    rig = Rig(tmp_path)
    bridge = FakeBridge()
    rig.core.opengolfsim = bridge  # type: ignore[assignment]
    assert rig.core.analysis is None
    try:
        _one_shot(rig)
        rig.core.handle(_shot_written(rig))
        assert bridge.written == [(1, False)]
        assert not [e for e in rig.events if isinstance(e, out.AnalysisWritten)]
    finally:
        rig.core.end_session()


def test_the_session_end_waits_a_short_time_and_tells_the_records_without_a_result(
    tmp_path: Path,
) -> None:
    gate = threading.Event()

    def blocked(_s: Any, d: Path, _r: Any) -> Any:
        gate.wait(10.0)
        return _build_from_example(int(d.name[:4]))

    rig = _live_rig(tmp_path, blocked, CoreConfig(live_analysis_close_s=0.2))
    try:
        _one_shot(rig)
        rig.core.handle(_shot_written(rig))
        start = time.perf_counter()
        rig.core.end_session()
        assert time.perf_counter() - start < 5.0
    finally:
        gate.set()
    texts = [e.text for e in rig.events if isinstance(e, out.Message) and e.source == "analysis"]
    assert any("1 shot records have no live analysis result (records 1)" in t for t in texts)


def test_the_pending_record_of_the_output_has_no_images(tmp_path: Path) -> None:
    rig = _live_rig(tmp_path, lambda _s, d, _r: _build_from_example(int(d.name[:4])))
    try:
        _one_shot(rig)
        (full,) = rig.writer.records
        assert full.cameras  # the record that the writer got keeps its images
        kept = rig.core._ogs_pending[1]
        assert kept.cameras == {} and kept.link_lines == [] and kept.radar.status == "none"
        assert kept.checks == full.checks and kept.labels is full.labels
        assert kept.trigger == full.trigger
    finally:
        rig.core.end_session()


def test_an_error_outside_the_analysis_is_told_and_the_output_gets_the_record(
    tmp_path: Path,
) -> None:
    def broken() -> Any:
        raise RuntimeError("no detector")

    rig = Rig(tmp_path)
    rig.core.analysis = LiveAnalysis(
        rig.session.folder,
        app=APP,
        submit_write=rig.writer.submit_task,
        put=rig.core.put,
        detector_factory=broken,
    )
    bridge = FakeBridge()
    rig.core.opengolfsim = bridge  # type: ignore[assignment]
    try:
        _one_shot(rig)
        rig.core.handle(_shot_written(rig))
        item = rig.core.inbox.get(timeout=10.0)
        assert isinstance(item, LiveFailed) and item.number == 1 and "no detector" in item.text
        rig.core.handle(item)
        (event,) = [e for e in rig.events if isinstance(e, out.AnalysisWritten)]
        assert not event.ok and "no detector" in event.text
        assert bridge.written == [(1, False)]
        assert rig.core._live_open == set()
    finally:
        rig.core.end_session()


def test_a_record_that_the_live_analysis_refuses_gives_the_event_without_a_result(
    tmp_path: Path,
) -> None:
    """Issue #91: the user interface shows "analysis..." until the event of the record comes.
    A refused record (a full queue, or the session ends) gets no analysis: the core tells it."""
    rig = _live_rig(tmp_path, lambda _s, d, _r: _build_from_example(int(d.name[:4])))
    bridge = rig.core.opengolfsim
    assert isinstance(bridge, FakeBridge) and rig.core.analysis is not None
    try:
        rig.core.analysis.close(0.0)  # each new job is refused
        _one_shot(rig)
        rig.core.handle(_shot_written(rig))
        (event,) = [e for e in rig.events if isinstance(e, out.AnalysisWritten)]
        assert event.number == 1 and not event.ok and event.result is None
        assert event.file is None and event.shot == {} and event.cameras_used is None
        assert event.text == "record 1: no live analysis (the session ends)"
        assert bridge.written == [(1, False)]  # the output gets the record one time
        assert rig.core._live_open == set()
    finally:
        rig.core.end_session()


def test_the_summary_keeps_the_cameras_of_the_result() -> None:
    obj = _example()
    assert summary_of(obj).cameras_used == tuple(obj["cameras_used"])
    obj["cameras_used"] = ["b"]
    assert summary_of(obj).cameras_used == ("b",)
    del obj["cameras_used"]
    assert summary_of(obj).cameras_used is None
    assert LiveSummary("failed", {}, "no ball", None, None).cameras_used is None


def _real_writer_rig(tmp_path: Path, analyse: Any, limit_s: float = 10.0) -> Rig:
    """A core rig with the real storage writer: its results go into the inbox of the core."""
    rig = Rig(tmp_path, config=CoreConfig(live_analysis_close_s=limit_s))
    writer = StorageWriter(rig.session.folder, rig.session.events, on_result=rig.core.put)
    writer.start()
    rig.core._writer = writer
    rig.core.analysis = LiveAnalysis(
        rig.session.folder,
        app=APP,
        session_id=rig.session.session_id,
        submit_write=writer.submit_task,
        put=rig.core.put,
        detector_factory=lambda: None,
        analyse=analyse,
    )
    rig.core.opengolfsim = FakeBridge()  # type: ignore[assignment]
    rig.real_writer = writer  # type: ignore[attr-defined]
    return rig


def test_the_last_shot_of_a_session_gets_its_result_and_its_output_at_the_end(
    tmp_path: Path,
) -> None:
    """Review R1 and R2: the core ends before the writer gives the result of the last record
    (no link: no grace time). The record still gets its analysis, the event, the message and
    the output, before the core ends."""

    def slow(_s: Any, d: Path, _r: Any) -> Any:
        time.sleep(0.5)  # the result ends during the wait of the session end
        return _build_from_example(int(d.name[:4]))

    rig = _real_writer_rig(tmp_path, slow)
    bridge = rig.core.opengolfsim
    assert isinstance(bridge, FakeBridge)
    try:
        _one_shot(rig)
        rig.core._link = None  # no grace time at the end
        rig.core.end_session()  # the WRITTEN of record 1 is still in the inbox (or to come)
    finally:
        rig.real_writer.close(10.0)  # type: ignore[attr-defined]
    assert (rig.session.records_dir / "0001_shot" / "analysis.json").is_file()
    (event,) = [e for e in rig.events if isinstance(e, out.AnalysisWritten)]
    assert event.ok and event.number == 1
    assert bridge.written == [(1, True)]
    texts = [e.text for e in rig.events if isinstance(e, out.Message) and e.source == "analysis"]
    assert event.text in texts
    assert not any("have no live analysis result" in t for t in texts)


def test_the_session_end_names_the_records_that_its_wait_did_not_cover(
    tmp_path: Path,
) -> None:
    gate = threading.Event()

    def blocked(_s: Any, d: Path, _r: Any) -> Any:
        gate.wait(10.0)
        return _build_from_example(int(d.name[:4]))

    rig = _real_writer_rig(tmp_path, blocked, limit_s=0.3)
    try:
        _one_shot(rig)
        rig.core._link = None
        start = time.perf_counter()
        rig.core.end_session()
        assert time.perf_counter() - start < 3.0
    finally:
        gate.set()
        rig.real_writer.close(10.0)  # type: ignore[attr-defined]
    texts = [e.text for e in rig.events if isinstance(e, out.Message) and e.source == "analysis"]
    assert any("1 shot records have no live analysis result (records 1)" in t for t in texts)


def test_a_write_result_during_the_wait_of_the_session_end_can_check_the_disk(
    tmp_path: Path,
) -> None:
    """Issue #293: the write result of a shot record comes during the wait of the live
    analysis at the session end (a slow computer). Its check of the free disk space needs the
    disk job runner: the runner closes after the wait. The record gets its live analysis and
    its output, and the session end has no error."""
    rig = _real_writer_rig(tmp_path, lambda _s, d, _r: _build_from_example(int(d.name[:4])))
    bridge = rig.core.opengolfsim
    assert isinstance(bridge, FakeBridge)
    writer = rig.real_writer  # type: ignore[attr-defined]
    gate = threading.Event()
    real_write = writer._write_record

    def held_write(record: Any, t0: float) -> Any:
        gate.wait(10.0)  # the record is written only when the wait of the session end starts
        return real_write(record, t0)

    writer._write_record = held_write
    real_finish = rig.core._finish_live_analysis
    disk_closed_at_wait: list[bool] = []

    # A disk result that comes during the wait is dropped: low free space, which gives a
    # warning and a disk status event if the core handles it.
    late_disk = JobDone("disk", DiskStatus(tmp_path, 5 * 10**9, 500 * 10**9, DiskLevel.LOW))

    def finish(limit_s: float) -> None:
        disk_closed_at_wait.append(rig.disk_jobs.closed)
        assert writer.pending >= 1  # the record is not written yet
        rig.core.put(late_disk)
        gate.set()  # its WRITTEN result comes during the wait
        real_finish(limit_s)

    rig.core._finish_live_analysis = finish  # type: ignore[method-assign]
    try:
        _one_shot(rig)
        level_before = rig.core.disk_level
        disk_events_before = len([e for e in rig.events if isinstance(e, out.DiskStatusEvent)])
        rig.core._link = None  # no grace time at the end
        rig.core.end_session()
    finally:
        gate.set()
        writer.close(10.0)
    assert disk_closed_at_wait == [False]
    assert rig.disk_jobs.closed  # the runner closes at the end
    assert "disk" in [d.tag for d in rig.disk_jobs.after_close]  # the check of the late record
    (event,) = [e for e in rig.events if isinstance(e, out.AnalysisWritten)]
    assert event.ok and event.number == 1
    assert bridge.written == [(1, True)]
    texts = [e.text for e in rig.events if isinstance(e, out.Message) and e.source == "analysis"]
    assert not any("have no live analysis result" in t for t in texts)
    # The late disk result: read from the inbox and dropped (no event, no warning).
    assert late_disk not in _inbox_items(rig.core)
    assert rig.core.disk_level == level_before
    disk_events = [e for e in rig.events if isinstance(e, out.DiskStatusEvent)]
    assert len(disk_events) == disk_events_before
    disk_texts = [e.text for e in rig.events if isinstance(e, out.Message) and e.source == "disk"]
    assert not any("less than 10 GB" in t for t in disk_texts)


def _inbox_items(core: Core) -> list[object]:
    items: list[object] = []
    while not core.inbox.empty():
        items.append(core.inbox.get_nowait())
    return items


# ---------------------------------------------------------------- the app (played shots)


class NoKeys:
    def __init__(self) -> None:
        self.closed = False

    def get(self, timeout: float) -> str | None:
        time.sleep(min(timeout, 0.05))
        return None

    def close(self) -> None:
        self.closed = True


@pytest.fixture(scope="module")
def source(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The ``ci`` session of the set full-driver at 0.6 m (two shots)."""
    out_dir = tmp_path_factory.mktemp("sets")
    args = ["sets", str(out_dir), "--size", "ci", "--set", "full-driver", "--distance", "0.6"]
    assert synth_main(args) == 0
    (folder,) = (out_dir / DEFAULT_PROFILE / "full-driver" / "0.60m").iterdir()
    return folder


def _played(tmp_path: Path) -> Path:
    (folder,) = [p for p in tmp_path.iterdir() if p.is_dir() and p.name != "replay"]
    return folder


def test_the_live_analysis_reports_the_microphone_with_the_sound_delay(
    source: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Issue #335: the club step of the live analysis gets ``mic_us`` minus the sound delay of the
    distance of the session calibration (0.6 m), for the reported difference. The flight fit
    gets no impact time (the setting ``mic_hint`` is off)."""
    from flopshot.analysis import pipeline

    seen: list[float | None] = []
    evidence: list[float | None] = []
    real, real_fit = pipeline.club, pipeline.fit_flight

    def spy(*args: Any, **kwargs: Any) -> Any:
        seen.append(kwargs["mic_impact_us"])
        return real(*args, **kwargs)

    def fit_flight(*args: Any, **kwargs: Any) -> Any:
        evidence.append(kwargs["impact_us"])
        return real_fit(*args, **kwargs)

    monkeypatch.setattr(pipeline, "club", spy)
    monkeypatch.setattr(pipeline, "fit_flight", fit_flight)
    data_root = tmp_path / "data"
    args = ["--sim", "--play", str(source), "--every", "1", "--data-root", str(data_root)]
    assert cli.main(args, keys=NoKeys()) == 0
    shots = [ref for ref in read_session(_played(data_root)).records if ref.kind == "shot"]
    assert len(shots) == 2
    mics = [
        json.loads((ref.path / "shot.json").read_text("utf-8"))["controller_record"]["mic_us"]
        for ref in shots
    ]
    delay_us = 0.6 / 343.0 * 1e6
    assert sorted(seen) == [pytest.approx(m - delay_us, abs=0.01) for m in sorted(mics)]
    assert evidence == [None, None]


def test_a_played_shot_gets_the_live_result_of_the_replay_tool(
    source: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    data_root = tmp_path / "data"
    args = ["--sim", "--play", str(source), "--every", "1", "--data-root", str(data_root)]
    assert cli.main(args, keys=NoKeys()) == 0
    text = capsys.readouterr().out
    folder = _played(data_root)
    data = read_session(folder)
    shots = [ref for ref in data.records if ref.kind == "shot"]
    assert len(shots) == 2
    live_objs = {}
    for ref in shots:
        files = sorted(p.name for p in ref.path.glob("analysis*.json"))
        assert files == ["analysis.json"]  # one live result for each record
        obj = json.loads((ref.path / "analysis.json").read_text("utf-8"))
        assert check_analysis_object(obj) == []
        assert obj["origin"] == "live" and obj["run"] == 1 and obj["record"] == ref.number
        # The played session has the synthetic mark: the synthetic calibration (auto).
        assert obj["calibration_id"] == "synthetic"
        live_objs[ref.number] = obj
        assert f"record {ref.number} analysis (analysis.json): " in text
    # The same analysis as the replay tool on the same records.
    copy_dir = tmp_path / "replay"
    shutil.copytree(folder, copy_dir)
    for f in glob.glob(str(copy_dir / "records" / "*" / "analysis*.json")):
        Path(f).unlink()
    summary = analyse_cli.run_replay(copy_dir)
    assert summary.errors == 0
    for number, obj in live_objs.items():
        (rec_dir,) = (copy_dir / "records").glob(f"{number:04d}_shot")
        replay = json.loads((rec_dir / "analysis.json").read_text("utf-8"))
        assert replay["origin"] == "replay"
        assert replay["result"] == obj["result"]
        assert replay["shot"] == obj["shot"]
        assert replay["cameras_used"] == obj["cameras_used"]


def test_played_shots_written_during_the_wait_of_the_session_end_get_their_result(
    source: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Issue #293, in the app: a slow writer gives the write results of the shot records only
    when the wait of the live analysis at the session end starts. Each record gets its live
    result and the session end has no error. The hold is an event, not a time: the test does
    not depend on the speed of the computer."""
    started = threading.Event()
    real_write = StorageWriter._write_record
    real_finish = Core._finish_live_analysis

    def held_write(self: StorageWriter, record: Any, t0: float) -> Any:
        if record.kind == "shot":
            started.wait(10.0)
        return real_write(self, record, t0)

    def finish(self: Core, limit_s: float) -> None:
        started.set()
        real_finish(self, limit_s)

    monkeypatch.setattr(StorageWriter, "_write_record", held_write)
    monkeypatch.setattr(Core, "_finish_live_analysis", finish)
    data_root = tmp_path / "data"
    args = ["--sim", "--play", str(source), "--every", "1", "--data-root", str(data_root)]
    assert cli.main(args, keys=NoKeys()) == 0
    capsys.readouterr()
    assert started.is_set()
    assert "job runner is closed" not in caplog.text
    data = read_session(_played(data_root))
    shots = [ref for ref in data.records if ref.kind == "shot"]
    assert len(shots) == 2
    for ref in shots:
        assert sorted(p.name for p in ref.path.glob("analysis*.json")) == ["analysis.json"]


def test_no_live_analysis_writes_no_result(
    source: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    args = ["--sim", "--play", str(source), "--every", "1", "--data-root", str(tmp_path)]
    assert cli.main([*args, "--no-live-analysis"], keys=NoKeys()) == 0
    capsys.readouterr()
    folder = _played(tmp_path)
    assert not list(folder.glob("records/*/analysis*.json"))


def test_a_slow_analysis_does_not_delay_the_next_shot(
    source: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real = LiveAnalysis._analysis
    done: list[tuple[int, float]] = []

    def slow(self: LiveAnalysis, session: Any, record_dir: Path, record: Any, versions: Any) -> Any:
        time.sleep(2.5)  # longer than the time between the two played shots
        done.append((record.number, time.time()))
        return real(self, session, record_dir, record, versions)

    monkeypatch.setattr(LiveAnalysis, "_analysis", slow)
    args = ["--sim", "--play", str(source), "--every", "1", "--data-root", str(tmp_path)]
    assert cli.main(args, keys=NoKeys()) == 0
    capsys.readouterr()
    folder = _played(tmp_path)
    # Record 2 was on the disk before the analysis of record 1 ended: the capture did not
    # wait for the analysis.
    (rec2,) = folder.glob("records/0002_shot")
    assert (rec2 / "shot.json").stat().st_mtime < done[0][1]
    # Each record still got its result, in sequence (the session end waits for them).
    assert [n for n, _ in done] == [1, 2]
    assert len(list(folder.glob("records/*/analysis.json"))) == 2
