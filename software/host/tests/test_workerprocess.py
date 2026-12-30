"""The setup of a worker process (``flopshot.workerprocess``, issue #582), and the workers of the
benchmarks."""

from __future__ import annotations

import contextlib
import ctypes
import logging
import multiprocessing
import os
import signal
import socket
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import worker_targets
from blas_rig import more_blas_threads

from flopshot import workerprocess
from flopshot.analysis import pipeline
from flopshot.analysis.detect import ClassicDetector
from flopshot.benchmark.sessionrun import run_sessions, worker_detector


def test_the_workers_of_the_benchmarks_have_one_thread_and_a_low_priority(tmp_path: Path) -> None:
    results: list[dict[str, Any]] = []
    calls = [(str(tmp_path), name) for name in "ab"]
    run_sessions(
        "prog", worker_targets.session_process, calls, work=tmp_path, jobs=2, done=results.append
    )
    assert len(results) == 2
    for r in results:
        assert r["pid"] != os.getpid()
        assert set(r["blas"]) <= {1} and r["opencv"] == 1 and r["ignores_ctrl_c"]
        assert r["detector"] == "SequentialDetector" and not r["qt"]
        if sys.platform != "win32":
            assert r["nice"] == min(19, os.nice(0) + workerprocess.NICE)


def test_no_worker_of_a_benchmark_stays_when_the_main_process_is_killed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    script = tmp_path / "script.py"
    script.write_text(
        "import sys\nfrom pathlib import Path\n"
        f"sys.path.append({str(Path(worker_targets.__file__).parent)!r})\n"
        "import worker_targets\nfrom flopshot.benchmark.sessionrun import run_sessions\n"
        "if __name__ == '__main__':\n"
        "    calls = [(sys.argv[1], name) for name in 'abc']\n"
        "    run_sessions('prog', worker_targets.session_that_waits, calls,\n"
        "                 work=Path(sys.argv[1]), jobs=2, done=print)\n",
        encoding="utf-8",
    )
    with socket.create_server(("127.0.0.1", 0)) as server:
        server.settimeout(60.0)
        monkeypatch.setenv(worker_targets.PORT, str(server.getsockname()[1]))
        main = subprocess.Popen([sys.executable, str(script), str(tmp_path)])
        try:
            lines = [server.accept()[0] for _ in range(2)]
            main.kill()  # no code of the main process runs any more
            for line in lines:
                line.settimeout(20.0)
                with contextlib.suppress(ConnectionError):
                    assert line.recv(1) == b""  # the process of the other side is at its end
        finally:
            main.kill()
            main.wait(60.0)


def test_one_process_has_one_blas_thread_and_no_other_limit(tmp_path: Path) -> None:
    """The time of an analysis with ``--jobs 1`` keeps its meaning (``sessionrun``)."""
    import cv2

    results: list[dict[str, Any]] = []
    before = cv2.getNumThreads()
    cv2.setNumThreads(3)
    try:
        with more_blas_threads():
            calls = [(str(tmp_path), "a")]
            run_sessions(
                "prog",
                worker_targets.session_process,
                calls,
                work=tmp_path,
                jobs=1,
                done=results.append,
            )
    finally:
        cv2.setNumThreads(before)
    (r,) = results
    assert r["pid"] == os.getpid() and worker_detector() is None
    assert set(r["blas"]) <= {1} and r["opencv"] == 3 and not r["ignores_ctrl_c"]
    assert r["detector"] == "NoneType"
    if sys.platform != "win32":
        assert r["nice"] == os.nice(0)


def test_the_frames_of_the_sequential_detector_have_no_threads(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    detector = workerprocess.SequentialDetector()
    assert (detector.name, detector.version) == (ClassicDetector.name, ClassicDetector.version)
    # The two conditions of ``pipeline.detect_frames`` for threads or another process.
    assert type(detector) is not pipeline.ClassicDetector
    assert not hasattr(detector, "detect_all")


class _Kernel32:
    """The two functions of the Windows API, with a handle that needs 64 bits."""

    HANDLE = 2**64 - 1

    def __init__(self, answer: int) -> None:
        self.calls: list[tuple[Any, ...]] = []

        def current() -> int:
            return self.HANDLE

        def set_class(*args: Any) -> int:
            self.calls.append(args)
            return answer

        self.GetCurrentProcess = current
        self.SetPriorityClass = set_class


def test_the_priority_on_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    kernel32 = _Kernel32(1)
    workerprocess._set_windows_priority(kernel32)
    assert kernel32.calls == [(_Kernel32.HANDLE, 0x4000)]
    assert kernel32.GetCurrentProcess.restype is ctypes.c_void_p
    assert kernel32.SetPriorityClass.argtypes == [ctypes.c_void_p, ctypes.c_uint32]
    monkeypatch.setattr(ctypes, "get_last_error", lambda: 5, raising=False)
    with pytest.raises(OSError, match="the error 5"):
        workerprocess._set_windows_priority(_Kernel32(0))


@pytest.mark.skipif(sys.platform != "win32", reason="the priority class of Windows")
def test_the_real_priority_on_windows() -> None:
    code = (
        "import ctypes\nfrom flopshot.workerprocess import prepare_worker\nprepare_worker()\n"
        "k = ctypes.WinDLL('kernel32')\nk.GetCurrentProcess.restype = ctypes.c_void_p\n"
        "k.GetPriorityClass.argtypes = [ctypes.c_void_p]\n"
        "print(k.GetPriorityClass(k.GetCurrentProcess()))\n"
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert int(done.stdout) == workerprocess.BELOW_NORMAL_PRIORITY_CLASS


def test_a_priority_that_cannot_be_set_is_a_log_line(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def refused() -> None:
        raise PermissionError("no")

    import flopshot.blasthreads as blasthreads

    limits: list[int] = []
    monkeypatch.setattr(workerprocess, "_set_low_priority", refused)
    monkeypatch.setattr(blasthreads, "limit_blas_threads", lambda: limits.append(1))
    before = signal.getsignal(signal.SIGINT)
    try:
        with caplog.at_level(logging.WARNING):
            workerprocess.prepare_worker()
        assert "cannot be set: no" in caplog.text and limits == [1]
        caplog.clear()
        workerprocess.prepare_worker(low_priority=False)
        assert not caplog.records
    finally:
        signal.signal(signal.SIGINT, before)


def test_the_import_is_cheap() -> None:
    """A new process can ignore Ctrl+C before it loads the large libraries."""
    code = (
        "import sys, flopshot.workerprocess\n"
        "print([m for m in ('numpy', 'cv2', 'PySide6') if m in sys.modules])\n"
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert done.stdout == "[]\n"


def test_only_a_child_process_ends_with_its_parent() -> None:
    assert multiprocessing.parent_process() is None
    with pytest.raises(AssertionError):
        workerprocess.end_with_parent()
