"""The worker processes of the live analysis (issue #571; ``flopshot.core.liveworker`` and
``LiveAnalysis`` of ``flopshot.core.analysis``).

The other tests calculate in their own process (``conftest.py``: ``FLOPSHOT_LIVE_WORKERS=0``). A
pair of workers needs approximately 1 s to start, thus one pair does more than one check here.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from multiprocessing import Pipe
from pathlib import Path
from typing import Any

import live_worker_targets as targets
import numpy as np
import pytest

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
    """Small sessions: two shots of a plain ball, and the shots of a marked ball."""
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
        assert answer.cpu_s > 0
    # The data of the spin step is only in the worker, and only for a marked ball.
    assert (rig.answers[0].extra["grid"] == 1) == marked
    assert (rig.answers[0].extra["fields"] > 0) == marked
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
    with _live(session) as rig:
        there = rig.shot(1, targets.fail)
        # The error of a frame, also of a frame that the helper detects: the first camera.
        frame = rig.shot(2, targets.fail_in_a_frame)
        assert rig.analysis.workers_lost == 0
    assert here["result"] == there["result"] == "failed"
    assert there["error"] == here["error"]
    assert "ValueError: a value of the test" in there["error"]
    assert "ValueError: frame of camera a" in frame["error"]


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
        assert rig.shot(1)["result"] == "ok"
        assert rig.shot(2)["result"] == "ok"
    assert len(made) == 1 and rig.analysis.workers_lost == 1  # no new pair: the limit is 0
    (message,) = rig.messages()
    assert reason in message.text
    assert _ended(made[0]._processes)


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
            assert rig.shot(1)["result"] == "ok"
            rig.clear()
    assert _NoStart.made == live.WORKER_RESTARTS + 1 == rig.analysis.workers_lost
    assert len(rig.messages()) == 1


def test_the_end_of_the_session_stops_a_worker_that_does_not_go_on(session: Path) -> None:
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
    assert [i.number for i in rig.items if isinstance(i, LiveFailed)] == [1]
    assert rig.messages() == [] and rig.analysis.workers_lost == 0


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


def test_the_error_of_the_first_frame_is_raised_also_from_the_helper() -> None:
    bad = (3, 5)
    shared, _ = _shared(
        targets.SimpleDetector(0.01, bad), _helper(targets.SimpleDetector(0.01, bad))
    )
    with pytest.raises((ValueError, AnalysisFailed), match="^frame 3$"):
        shared.detect_all(_work(6))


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
    assert [r["result"] for r in results] == ["ok", "ok"]
