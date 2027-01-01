"""The worker processes of the live analysis (issue #571; ``flopshot.core.liveworker`` and
``LiveAnalysis`` of ``flopshot.core.analysis``).

The other tests calculate in their own process (``conftest.py``: ``FLOPSHOT_LIVE_WORKERS=0``). A
pair of workers needs approximately 1 s to start, thus one pair does more than one check here.
"""

from __future__ import annotations

import contextlib
import json
import logging
import multiprocessing
import os
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from multiprocessing import Pipe
from pathlib import Path
from typing import Any

import live_worker_targets as targets
import numpy as np
import pytest
from core_rig import Rig

from flopshot.core import analysis as live
from flopshot.core import liveworker
from flopshot.core.analysis import LiveAnalysis, LiveFailed, LiveMessage
from flopshot.core.liveworker import (
    AnalysisFailed,
    AnalysisWorkers,
    SharedDetector,
    WorkerLost,
    helper_process,
    main_process,
)
from flopshot.runner import cli
from flopshot.storage.model import AppInfo
from flopshot.synth.cli import main as synth_main

#: The limit of each wait of a test for an event that comes in some seconds (a busy computer).
LIMIT_S = 60.0


@pytest.fixture(scope="module")
def sources(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """Small sessions: two shots of a plain ball, and the shots of a marked ball.

    The images are 320 x 200 px: a ball speed is only estimated there (``partial``)."""
    out = tmp_path_factory.mktemp("sets")
    found = {}
    for name in ("full-driver", "spin-placed"):
        args = ["sets", str(out / name), "--size", "ci", "--set", name, "--distance", "0.6"]
        assert synth_main(args) == 0
        (found[name],) = (p.parent for p in (out / name).rglob("session.json"))
    return found


@pytest.fixture
def session(sources: dict[str, Path], tmp_path: Path) -> Path:
    folder = tmp_path / "session"
    shutil.copytree(sources["full-driver"], folder)
    return folder


def _records(folder: Path) -> list[Path]:
    return sorted(p.parent for p in folder.rglob("shot.json"))


class Live:
    """A ``LiveAnalysis`` whose writer writes at once."""

    def __init__(self, folder: Path, workers: bool = True, **kwargs: Any) -> None:
        self.folder = folder
        self.items: list[object] = []
        self.answers: list[liveworker.Answer] = []
        self.analysis = LiveAnalysis(
            folder,
            app=AppInfo("test"),
            submit_write=lambda fn, *, name: fn(),
            put=self.items.append,
            worker_processes=workers,
            **kwargs,
        )
        self.analysis.worker_answer = self.answers.append

    def shot(self, number: int, run: liveworker.Run | None = None) -> dict[str, Any]:
        """The analysis of the record ``number`` (1, 2, ...): the object of its file."""
        self.analysis.worker_run = run
        path = _records(self.folder)[number - 1]
        assert self.analysis.submit(number, path)[0]
        end = time.monotonic() + 2 * LIMIT_S
        while self.analysis.waiting:
            assert time.monotonic() < end
            time.sleep(0.005)
        return json.loads((path / "analysis.json").read_text(encoding="utf-8"))

    def clear(self) -> None:
        for path in self.folder.rglob("analysis*.json"):
            path.unlink()

    def messages(self) -> list[LiveMessage]:
        return [m for m in self.items if isinstance(m, LiveMessage)]


@contextlib.contextmanager
def _live(folder: Path, workers: bool = True, **kwargs: Any) -> Iterator[Live]:
    rig = Live(folder, workers, **kwargs)
    try:
        yield rig
    finally:
        rig.analysis.close(LIMIT_S)


def _same(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """Equal files, without the time of the calculation and the time of the file."""

    def values(obj: dict[str, Any]) -> dict[str, Any]:
        times = {k: v for k, v in obj["times"].items() if k != "duration_ms"}
        return {**obj, "times": times, "created_utc": None}

    return json.dumps(values(a), sort_keys=True) == json.dumps(values(b), sort_keys=True)


def _ended(processes: list[Any]) -> bool:
    for process in processes:
        process.join(LIMIT_S)
    return len(processes) == 2 and all(p.exitcode is not None for p in processes)


# ---------------------------------------------------------------- the results


@pytest.mark.parametrize("name", ["full-driver", "spin-placed"])
def test_the_workers_give_the_file_of_the_app_process(
    sources: dict[str, Path], tmp_path: Path, name: str, caplog: pytest.LogCaptureFixture
) -> None:
    folder = tmp_path / "session"
    shutil.copytree(sources[name], folder)
    count = len(_records(folder))
    assert count >= 2
    marked = name == "spin-placed"
    with _live(folder, workers=False) as rig:
        here = [rig.shot(n + 1) for n in range(count)]
        assert rig.answers == []
        rig.clear()
    with _live(folder) as rig:
        if marked:
            assert rig.analysis.ball_type("marked")
            thread = rig.analysis.warm_up_thread
            assert thread is not None
            rig.analysis.start()
            thread.join(LIMIT_S)
            assert rig.analysis.warm_up_s is not None and rig.analysis.warm_up_s > 0
        there = [rig.shot(n + 1, targets.tell_the_process) for n in range(count)]
        assert rig.analysis.workers_lost == 0 and rig.messages() == []
        workers = rig.analysis._workers
        assert workers is not None
        pids, processes = workers.pids, workers._processes
    for a, b in zip(here, there, strict=True):
        assert a["result"] in ("ok", "partial") and a["detector"] == "classic"
        assert _same(a, b)
    # The calculation was in the main worker: one thread for each library, no Qt.
    for answer in rig.answers:
        assert answer.extra["pid"] == pids[0] != os.getpid()
        assert answer.extra["qt"] == []
        assert set(answer.extra["blas"]) <= {1} and answer.extra["opencv"] == 1
        assert answer.extra["ignores_ctrl_c"]
        assert answer.cpu_s > 0
    # The data of the spin step is only in the worker, and only for a marked ball.
    assert (rig.answers[0].extra["grid"] == 1) == marked
    assert (rig.answers[0].extra["fields"] > 0) == marked
    # The warm-up made it, not the first shot.
    assert (rig.answers[0].extra["grid_before"] == 1) == marked
    assert (rig.answers[0].extra["fields_before"] > 0) == marked
    # The log lines of the worker are in the log of the app.
    assert caplog.text.count("a line of the worker") == count
    # The session end ended the two processes.
    assert _ended(processes)


def test_an_error_of_the_analysis_gives_the_text_of_the_app_process(
    session: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from flopshot.analysis import pipeline

    def analyse_record(*_args: object) -> None:
        raise ValueError("a value of the test")

    with monkeypatch.context() as patch, _live(session, workers=False) as rig:
        patch.setattr(pipeline, "analyse_record", analyse_record)
        here = rig.shot(1)
        rig.clear()
    pair = (main_process, targets.helper_that_fails_in_a_frame)
    with _live(session, make_workers=lambda: AnalysisWorkers(targets=pair)) as rig:
        there = rig.shot(1, targets.fail)
        # The error of a frame, also of a frame that the helper detects: the first camera.
        frame = rig.shot(2, targets.fail_in_a_frame)
        assert rig.analysis.workers_lost == 0
    assert here["result"] == there["result"] == "failed"
    assert there["error"] == here["error"]
    assert "ValueError: a value of the test" in there["error"]
    assert "ValueError: frame of camera a" in frame["error"]


def test_an_error_only_in_the_detector_of_the_main_worker(
    session: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The helper is correct: the shot has the error of the main worker, and the next shot is
    correct."""
    with _live(session, workers=False) as rig:
        here = rig.shot(2)
        rig.clear()
    file = tmp_path / "main-has-a-frame"
    monkeypatch.setenv("TEST_MAIN_FRAME_FILE", str(file))
    pair = (main_process, targets.helper_that_waits_for_the_main_worker)
    with _live(session, make_workers=lambda: AnalysisWorkers(targets=pair)) as rig:
        failed = rig.shot(1, targets.fail_in_a_frame_of_the_main_worker)
        assert file.exists()
        good = rig.shot(2)
        # Only a shot without an error gives an answer: that one is from the same workers.
        assert rig.analysis.workers_lost == 0 and len(rig.answers) == 1
    assert failed["result"] == "failed"
    assert "ValueError: a frame of the main worker" in failed["error"]
    assert good["result"] in ("ok", "partial") and _same(good, here)


# ---------------------------------------------------------------- workers that are lost


def test_a_lost_worker_loses_no_result(session: Path, caplog: pytest.LogCaptureFixture) -> None:
    """A crash, then a worker that does not go on, then good workers again: each shot has its
    result, and the user gets one message."""
    with _live(session, workers=False) as rig:
        here = [rig.shot(1), rig.shot(2)]
        rig.clear()

    def make() -> AnalysisWorkers:
        return AnalysisWorkers(work_limit_s=3.0)

    with _live(session, make_workers=make) as rig:
        first = rig.analysis._workers
        assert first is not None
        assert _same(rig.shot(1, targets.crash), here[0])
        assert rig.analysis.workers_lost == 1 and _ended(first._processes)
        rig.clear()
        start = time.monotonic()
        assert _same(rig.shot(1, targets.hang), here[0])
        assert time.monotonic() - start >= 3.0
        assert rig.analysis.workers_lost == 2 and rig.answers == []
        assert rig.analysis._workers is not None
        rig.analysis._workers.work_limit_s = LIMIT_S
        assert _same(rig.shot(2, targets.tell_the_process), here[1])
        assert len(rig.answers) == 1 and rig.analysis.workers_lost == 2
    (message,) = rig.messages()
    assert message.level == "warning" and "The app calculates the shot itself" in message.text
    assert caplog.text.count("the worker processes are lost") == 2
    assert "it gave no answer in 3 s" in caplog.text


@pytest.mark.parametrize(
    ("pair", "reason"),
    [
        ((targets.ends_at_once, helper_process), "it stopped"),
        ((targets.stops_with_an_error, helper_process), "ImportError: no such module"),
        ((targets.never_ready, helper_process), "it did not start in 1 s"),
        ((main_process, targets.helper_ends_at_the_first_frame), "it stopped"),
        ((targets.main_with_a_wrong_number, helper_process), "does not belong to the request"),
    ],
)
def test_a_worker_that_does_not_start_loses_no_result(
    session: Path, pair: Any, reason: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(live, "WORKER_RESTARTS", 0)
    limit = 1.0 if pair[0] is targets.never_ready else LIMIT_S
    made: list[AnalysisWorkers] = []

    def make() -> AnalysisWorkers:
        made.append(AnalysisWorkers(start_limit_s=limit, targets=pair))
        return made[-1]

    with _live(session, make_workers=make) as rig:
        assert rig.shot(1)["result"] in ("ok", "partial")
        assert rig.shot(2)["result"] in ("ok", "partial")
    assert len(made) == 1 and rig.analysis.workers_lost == 1  # no new pair: the limit is 0
    (message,) = rig.messages()
    assert reason in message.text
    assert _ended(made[0]._processes)


def test_an_error_in_the_app_gives_no_shot_the_result_of_another(
    session: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An error on the side of the app, before, during and after the send of a shot: that shot
    and the next one have their own results."""
    monkeypatch.setattr(live, "WORKER_RESTARTS", 100)
    with _live(session, workers=False) as rig:
        here = [rig.shot(1), rig.shot(2)]
        rig.clear()
    assert here[0]["shot"] != here[1]["shot"]
    real_wait = liveworker.wait
    faults: list[str] = []

    def no_memory(*args: Any, **kwargs: Any) -> Any:
        if threading.current_thread().name == "core-live-analysis" and not faults:
            faults.append("wait")
            raise MemoryError("no memory in the test")
        return real_wait(*args, **kwargs)

    class NoThread(threading.Timer):
        def start(self) -> None:
            faults.append("timer")
            raise RuntimeError("can't start new thread")

    with _live(session) as rig:
        assert _same(rig.shot(2), here[1])  # the workers are ready
        cases: list[tuple[str, Any]] = [
            ("timer", None),
            ("send", targets.CannotBeSent()),
            ("send", lambda calculate: (calculate(), None)),  # cannot be pickled
            ("wait", None),
            ("receive", targets.answer_cannot_be_read),
        ]
        for lost, (step, run) in enumerate(cases, 1):
            pair = rig.analysis._workers
            assert pair is not None
            faults.clear()
            with monkeypatch.context() as patch:
                if step == "timer":
                    patch.setattr(threading, "Timer", NoThread)
                elif step == "wait":
                    patch.setattr(liveworker, "wait", no_memory)
                assert _same(rig.shot(1, run), here[0]), step
            assert faults == ([step] if step in ("timer", "wait") else [])
            assert rig.analysis.workers_lost == lost and _ended(pair._processes), step
            answers = len(rig.answers)
            assert _same(rig.shot(2), here[1]), step
            assert len(rig.answers) == answers + 1  # from the new pair
            rig.clear()
        assert len(rig.messages()) == 1


def test_an_error_in_the_app_during_the_warm_up_does_not_change_the_shots(
    session: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def no_memory(*_args: object) -> None:
        raise MemoryError("no memory in the test")

    with _live(session) as rig:
        assert rig.shot(1)["result"] in ("ok", "partial")
        workers = rig.analysis._workers
        assert workers is not None
        with monkeypatch.context() as patch:
            patch.setattr(liveworker, "wait", no_memory)
            with pytest.raises(MemoryError):
                workers.warm_up()
        # The answer that nobody read is not the answer of a second call.
        with pytest.raises(WorkerLost):
            workers.warm_up()
        assert rig.shot(2)["result"] in ("ok", "partial")
        assert rig.analysis.workers_lost == 0 and len(rig.answers) == 2
        # An error with a shot ends the pair at once.
        with pytest.raises(WorkerLost, match="MemoryError"):
            workers.analyse(None, targets.CannotBeSent())
        assert _ended(workers._processes)


def test_the_workers_that_replace_lost_ones_make_the_warm_up_again(
    sources: dict[str, Path], tmp_path: Path
) -> None:
    folder = tmp_path / "session"
    shutil.copytree(sources["spin-placed"], folder)

    class Told(AnalysisWorkers):
        def __init__(self) -> None:
            super().__init__()
            self.warm = threading.Event()
            made.append(self)

        def warm_up(self) -> float:
            seconds = super().warm_up()
            self.warm.set()
            return seconds

    made: list[Told] = []
    with _live(folder, make_workers=Told) as rig:
        rig.analysis.start()
        assert rig.analysis.ball_type("marked")
        assert made[0].warm.wait(LIMIT_S)
        rig.shot(1, targets.crash)
        assert rig.analysis.workers_lost == 1 and len(made) == 2
        assert made[1].warm.wait(LIMIT_S)
        rig.shot(2, targets.tell_the_process)
    (answer,) = rig.answers
    assert answer.extra["grid_before"] == 1 and answer.extra["fields_before"] > 0


class _NoStart:
    """A pair whose processes the system does not start."""

    made = 0

    def __init__(self) -> None:
        type(self).made += 1

    def start(self) -> None:
        raise OSError("no process")

    def stop(self) -> None:
        pass


def test_the_number_of_new_workers_has_a_limit(session: Path) -> None:
    _NoStart.made = 0
    with _live(session, make_workers=_NoStart) as rig:
        for _ in range(live.WORKER_RESTARTS + 3):
            assert rig.shot(1)["result"] in ("ok", "partial")
            rig.clear()
    assert _NoStart.made == live.WORKER_RESTARTS + 1 == rig.analysis.workers_lost
    assert len(rig.messages()) == 1


def test_the_end_of_the_session_stops_a_worker_that_does_not_go_on(
    session: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, "flopshot.core")
    rig = Live(session)
    rig.analysis.worker_run = targets.hang
    record = _records(session)[0]
    rig.analysis.submit(1, record)
    rig.analysis.submit(2, _records(session)[1])
    workers = rig.analysis._workers
    assert workers is not None
    end = time.monotonic() + LIMIT_S
    while not workers._ready and time.monotonic() < end:
        time.sleep(0.01)
    start = time.monotonic()
    assert rig.analysis.close(0.2) == 2
    assert time.monotonic() - start < 5.0
    rig.analysis._thread.join(LIMIT_S)
    assert _ended(workers._processes)
    # No file, no calculation in the app, no message of lost workers: the session is at its end.
    assert list(session.rglob("analysis*.json")) == []
    text = "the session ended before the end of the calculation"
    assert [i for i in rig.items if isinstance(i, LiveFailed)] == [LiveFailed(1, text)]
    assert rig.messages() == [] and rig.analysis.workers_lost == 0
    # A usual session end: one information line, no error and no traceback.
    (line,) = [r for r in caplog.records if r.name.startswith("flopshot.core")]
    assert line.levelno == logging.INFO and line.exc_info is None
    assert line.getMessage() == f"live analysis: record 1: {text}"


@pytest.mark.parametrize("in_work", [False, True])
@pytest.mark.parametrize("step", ["_end_camera_sync", "_finish_live_analysis"])
def test_no_worker_stays_after_a_session_end_with_an_error(
    session: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, step: str, in_work: bool
) -> None:
    """A step of the session end fails, with and without a calculation that does not end."""

    def bad(*_args: object) -> None:
        raise ValueError("a step failed (test)")

    core = Rig(tmp_path / "core").core
    rig = Live(session)
    core.analysis = rig.analysis
    rig.shot(1)  # the workers run
    workers = rig.analysis._workers
    assert workers is not None
    if in_work:
        rig.analysis.worker_run = targets.hang
        assert rig.analysis.submit(2, _records(session)[1])[0]
    monkeypatch.setattr(core, step, bad)
    with pytest.raises(ValueError, match="a step failed"):
        core.end_session()
    assert core.ended
    # The thread first: it waits for the processes, and only one thread can do that at a time.
    rig.analysis._thread.join(LIMIT_S)
    assert not rig.analysis._thread.is_alive()
    assert _ended(workers._processes)
    assert rig.analysis.close(0.0) == 0  # one more close does no harm


def test_an_error_of_the_close_does_not_hide_the_error_of_the_session_end(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    class Bad:
        def close(self, timeout: float) -> int:
            raise RuntimeError("no close (test)")

    def bad() -> None:
        raise ValueError("a step failed (test)")

    core = Rig(tmp_path).core
    core.analysis = Bad()  # type: ignore[assignment]
    monkeypatch.setattr(core, "_end_camera_sync", bad)
    with pytest.raises(ValueError, match="a step failed"):
        core.end_session()
    assert core.ended and "no close (test)" in caplog.text


# ---------------------------------------------------------------- the switch


def test_the_switch_of_the_workers(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def make(**kwargs: Any) -> bool:
        analysis = LiveAnalysis(
            tmp_path,
            app=AppInfo("test"),
            submit_write=lambda fn, *, name: None,
            put=lambda item: None,
            **kwargs,
        )
        return analysis._workers is not None

    assert os.environ[live.WORKERS_VARIABLE] == "0" and not make()  # conftest.py
    monkeypatch.delenv(live.WORKERS_VARIABLE)
    assert make() and not make(worker_processes=False)
    # An object of a test stays in the process of the app.
    assert not make(detector_factory=lambda: None)
    assert not make(analyse=lambda *a: lambda run: {})
    assert not make(warm_up=lambda: None)


# ---------------------------------------------------------------- the work of the two


@dataclass(frozen=True)
class _Flashes:
    camera: str
    stream_flashes: int


def _shared(
    detector: Any, answer: Callable[[Any], None]
) -> tuple[SharedDetector, threading.Thread]:
    """A ``SharedDetector`` whose helper is a thread that calls ``answer(pipe)``."""
    main, helper = Pipe()
    thread = threading.Thread(target=answer, args=(helper,), daemon=True)
    thread.start()
    return SharedDetector(detector, main), thread


def _work(count: int) -> list[tuple[np.ndarray, targets.Context]]:
    return [
        (np.full((4, 4), k, np.uint8), targets.Context("a" if k < count // 2 else "b"))
        for k in range(count)
    ]


def _helper(detector: targets.SimpleDetector) -> Callable[[Any], None]:
    def answer(pipe: Any) -> None:
        with contextlib.suppress(EOFError, OSError):
            while True:
                image, context = pipe.recv()
                out = liveworker._Detected(cpu_s=0.25)
                try:
                    out.result = detector.detect(image, context)
                except Exception as exc:
                    out.error = liveworker._error(exc)
                pipe.send(out)

    return answer


@pytest.mark.parametrize("count", [0, 1, 2, 7])
def test_the_two_workers_divide_the_frames_and_keep_their_sequence(count: int) -> None:
    mine, other = targets.SimpleDetector(0.01), targets.SimpleDetector(0.01)
    shared, _ = _shared(mine, _helper(other))
    work = _work(count)
    assert shared.detect_all(work) == [(k, c.camera) for k, (_, c) in enumerate(work)]
    assert sorted([*mine.seen, *other.seen]) == list(range(count))
    if count > 1:
        assert mine.seen and other.seen
    assert shared.take_cpu_s() == pytest.approx(0.25 * len(other.seen))
    assert shared.take_cpu_s() == 0.0


@pytest.mark.parametrize("count", [0, 1, 5])
def test_the_helper_detects_while_the_main_worker_does_the_other_work(count: int) -> None:
    """Issue #418: the flight fit does not wait for the detections."""
    mine, other = targets.SimpleDetector(0.01), targets.SimpleDetector(0.01)
    shared, _ = _shared(mine, _helper(other))
    before: list[int] = []

    def beside() -> None:
        end = time.monotonic() + LIMIT_S
        while count and not other.seen and time.monotonic() < end:
            time.sleep(0.005)
        before.append(len(mine.seen))

    work = _work(count)
    assert shared.detect_all(work, beside) == [(k, c.camera) for k, (_, c) in enumerate(work)]
    assert before == [0]
    assert bool(other.seen) == bool(count)
    assert sorted([*mine.seen, *other.seen]) == list(range(count))


def test_an_error_of_the_other_work_comes_after_those_of_the_frames() -> None:
    def beside() -> None:
        raise RuntimeError("the other work")

    for bad, error in (((), "^the other work$"), ((2,), "^frame 2$")):
        mine, other = targets.SimpleDetector(0.0, bad), targets.SimpleDetector(0.0, bad)
        shared, _ = _shared(mine, _helper(other))
        with pytest.raises((RuntimeError, ValueError, AnalysisFailed), match=error):
            shared.detect_all(_work(4), beside)
        # No answer of the helper stays in the pipe for the next shot.
        assert sorted([*mine.seen, *other.seen]) == list(range(4))


def test_the_frames_with_the_most_flashes_are_first() -> None:
    other = targets.SimpleDetector()
    shared, _ = _shared(targets.SimpleDetector(), _helper(other))

    def until_all_are_detected() -> None:
        end = time.monotonic() + LIMIT_S
        while len(other.seen) < 4 and time.monotonic() < end:
            time.sleep(0.005)

    flashes = (1, 5, 2, 5)
    work = [(image, _Flashes(c.camera, n)) for (image, c), n in zip(_work(4), flashes, strict=True)]
    found = shared.detect_all(work, until_all_are_detected)
    assert found == [(k, c.camera) for k, (_, c) in enumerate(work)]
    assert other.seen == [1, 3, 2, 0]


def test_the_error_of_the_first_frame_is_raised_also_from_the_helper() -> None:
    bad = (3, 5)
    shared, _ = _shared(
        targets.SimpleDetector(0.01, bad), _helper(targets.SimpleDetector(0.01, bad))
    )
    with pytest.raises((ValueError, AnalysisFailed), match="^frame 3$"):
        shared.detect_all(_work(6))


def test_the_helper_has_one_thread_and_gives_its_log_lines() -> None:
    """The process of the helper alone: one frame, one answer."""
    context = multiprocessing.get_context("spawn")
    pipe, main = context.Pipe()
    helper = context.Process(
        target=targets.helper_that_tells, args=(main, logging.WARNING), daemon=True
    )
    helper.start()
    main.close()
    try:
        pipe.send(_work(1)[0])
        assert pipe.poll(LIMIT_S)
        answer = pipe.recv()
        assert isinstance(answer, liveworker._Detected) and answer.error is None
        assert answer.result["opencv"] == 1 and set(answer.result["blas"]) <= {1}
        assert answer.result["ignores_ctrl_c"]
        assert [r.getMessage() for r in answer.logs] == ["a line of the helper"]
        pipe.close()
        helper.join(LIMIT_S)
        assert helper.exitcode == 0  # the closed pipe ends it
    finally:
        helper.kill()
        helper.join(LIMIT_S)


def test_the_main_worker_keeps_the_log_lines_of_the_helper() -> None:
    record = logging.makeLogRecord({"msg": "a line of the helper"})

    def answer(pipe: Any) -> None:
        with contextlib.suppress(EOFError, OSError):
            while True:
                pipe.recv()
                pipe.send(liveworker._Detected(logs=[record]))

    main, helper = Pipe()
    threading.Thread(target=answer, args=(helper,), daemon=True).start()
    logs = liveworker._LogList()
    detector = targets.SimpleDetector(0.05)
    SharedDetector(detector, main, logs).detect_all(_work(4))
    count = 4 - len(detector.seen)
    assert count > 0
    assert [r.getMessage() for r in logs.take()] == ["a line of the helper"] * count


def test_a_helper_that_ends_is_no_error_of_the_analysis() -> None:
    shared, _ = _shared(targets.SimpleDetector(0.05), lambda pipe: pipe.close())
    with pytest.raises(liveworker._HelperLost):
        shared.detect_all(_work(4))
    assert not issubclass(liveworker._HelperLost, Exception)


def test_a_pair_that_was_stopped_gives_no_answer() -> None:
    workers = AnalysisWorkers()
    with pytest.raises(WorkerLost):
        workers.analyse(None)
    workers.kill()
    workers.stop()


# ---------------------------------------------------------------- the app process


def _child(code: str, *args: str, **kwargs: Any) -> subprocess.Popen[str]:
    env = {k: v for k, v in os.environ.items() if k != live.WORKERS_VARIABLE}
    env["PYTHONPATH"] = str(Path(__file__).parent)
    env.update(kwargs.pop("env", {}))
    return subprocess.Popen(
        [sys.executable, "-c", code, *args],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        **kwargs,
    )


#: A process with the live analysis. The two workers connect to the port of the test.
_APP = """
import sys, time
from pathlib import Path
import live_worker_targets as targets
from flopshot.core.analysis import LiveAnalysis
from flopshot.core.liveworker import AnalysisWorkers
from flopshot.storage.model import AppInfo
folder = Path(sys.argv[1])
pair = (targets.main_with_a_line, targets.helper_with_a_line)
a = LiveAnalysis(folder, app=AppInfo("test"), submit_write=lambda fn, *, name: fn(),
                 put=print, make_workers=lambda: AnalysisWorkers(targets=pair))
a.worker_run = targets.hang if sys.argv[2] == "hang" else None
a.submit(1, sorted(p.parent for p in folder.rglob("shot.json"))[0])
while a.waiting and not (a._workers and a._workers._ready):
    time.sleep(0.01)
print("in work", flush=True)
"""


@pytest.fixture
def lines() -> Iterator[socket.socket]:
    server = socket.create_server(("127.0.0.1", 0))
    server.settimeout(LIMIT_S)
    yield server
    server.close()


def _accept(server: socket.socket) -> list[socket.socket]:
    found = [server.accept()[0] for _ in range(2)]
    for line in found:
        line.settimeout(LIMIT_S)
    return found


def _closed(line: socket.socket) -> bool:
    """True when the process of the other side is at its end (the system closed its side)."""
    try:
        return line.recv(1) == b""
    except ConnectionError:
        return True


def test_no_worker_stays_when_the_app_process_stops_suddenly(
    session: Path, lines: socket.socket
) -> None:
    """The main worker is in a calculation that does not end, the helper waits."""
    port = str(lines.getsockname()[1])
    code = _APP + "time.sleep(600)\n"
    app = _child(code, str(session), "hang", env={"TEST_LINE_PORT": port})
    try:
        workers = _accept(lines)
        assert app.stdout is not None and app.stdout.readline() == "in work\n"
        app.kill()  # SIGKILL, TerminateProcess: no code of the app runs any more
        assert all(_closed(line) for line in workers)
    finally:
        app.kill()
        app.communicate(timeout=LIMIT_S)


@pytest.mark.skipif(sys.platform == "win32", reason="sends SIGINT to a process group")
def test_ctrl_c_goes_only_to_the_app(session: Path, lines: socket.socket) -> None:
    """Ctrl+C in the console goes to each process, here also in the start of the workers. They
    print nothing and continue: the session end of the app gets the result."""
    code = (
        "import signal\nsignal.signal(signal.SIGINT, lambda *a: None)\n"
        + _APP.replace("while a.waiting", "print('started', flush=True)\nwhile a.waiting")
        + "print(a.close(60), a.workers_lost, flush=True)\n"
    )
    port = str(lines.getsockname()[1])
    app = _child(code, str(session), "-", env={"TEST_LINE_PORT": port}, start_new_session=True)
    try:
        assert app.stdout is not None and app.stdout.readline() == "started\n"
        for _ in range(20):
            os.killpg(app.pid, signal.SIGINT)
            time.sleep(0.05)
        out, err = app.communicate(timeout=2 * LIMIT_S)
    finally:
        app.kill()
    assert out == "in work\n0 0\n" and err == ""
    assert all(_closed(line) for line in _accept(lines))
    assert len(list(session.rglob("analysis.json"))) == 1


def test_the_workers_run_without_a_console(session: Path, tmp_path: Path) -> None:
    """``flopshot-app`` runs with ``pythonw``: ``sys.stdout`` and ``sys.stderr`` are None, or an
    object of ``flopshot.gui`` without a file descriptor."""
    code = (
        "import sys\nfrom flopshot import gui\n"
        "from pathlib import Path\n"
        "sys.stdout = sys.stderr = None\n"
        "def run(argv):\n"
        "    from flopshot.core.analysis import LiveAnalysis\n"
        "    from flopshot.storage.model import AppInfo\n"
        "    folder = Path(argv[0])\n"
        "    items = []\n"
        "    a = LiveAnalysis(folder, app=AppInfo('test'), submit_write=lambda fn, *, name: fn(),\n"
        "                     put=items.append)\n"
        "    a.submit(1, sorted(p.parent for p in folder.rglob('shot.json'))[0])\n"
        "    left = a.close(100)\n"
        "    ok = not left and not items and a.workers_lost == 0 and a.workers_cpu_s > 0\n"
        "    return 0 if ok else 7\n"
        "sys.exit(gui.main([sys.argv[1]], run=run, show=lambda *a: None))\n"
    )
    kwargs: dict[str, Any] = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
    app = _child(code, str(session), **kwargs)
    out, err = app.communicate(timeout=2 * LIMIT_S)
    assert app.returncode == 0, out + err
    assert len(list(session.rglob("analysis.json"))) == 1


class _NoKeys:
    def get(self, timeout: float) -> str | None:
        time.sleep(min(timeout, 0.05))
        return None

    def close(self) -> None:
        pass


def test_a_session_of_the_runner_uses_the_workers(
    sources: dict[str, Path],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """``flopshot-record --sim --play``: the core makes the live analysis with the workers, and
    the end of the session ends them."""
    monkeypatch.delenv(live.WORKERS_VARIABLE)
    made: list[LiveAnalysis] = []
    pairs: list[AnalysisWorkers | None] = []

    class Kept(LiveAnalysis):
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, **kwargs)
            made.append(self)
            pairs.append(self._workers)

    monkeypatch.setattr("flopshot.core.core.LiveAnalysis", Kept)
    caplog.set_level(logging.WARNING)
    args = ["--sim", "--play", str(sources["full-driver"]), "--every", "1"]
    assert cli.main([*args, "--data-root", str(tmp_path / "data")], keys=_NoKeys()) == 0
    (analysis,), (pair,) = made, pairs
    assert pair is not None and _ended(pair._processes)
    assert analysis.workers_lost == 0 and analysis.workers_cpu_s > 0
    results = [json.loads(p.read_text(encoding="utf-8")) for p in tmp_path.rglob("analysis.json")]
    assert [r["result"] in ("ok", "partial") for r in results] == [True, True]
