"""The loop over the sessions of a benchmark run, for the commands ``flopshot-benchmark-v4``
and ``flopshot-benchmark-v8`` (issue #344).

``run_sessions`` calls the session function of the command (make or use again one session,
analyse it) for each session of the run, in this process or in worker processes. The main
process writes each finished session to the index of the work folder (``sets.json``) and gives
the result to the command, which writes its tables.

Rules for the worker processes (as ``flopshot.synth.parallel``):

- The start method is ``spawn`` on each platform (the only method on Windows): the session
  function must be a function of a module (no lambda, no local function), and its arguments and
  its result must be plain data.
- The pool gets a new session only when a worker is free. ``ProcessPoolExecutor`` puts one more
  task than its workers into a queue that it cannot cancel, thus a session that waits in the
  pool could start after an error.
- A worker ignores Ctrl+C: the main process gets it and stops the workers. The main process
  reads it only between two steps of the loop (``HoldCtrlC``): a ``KeyboardInterrupt`` in the code
  of ``concurrent.futures`` can leave a lock closed, and the process then never ends.
- A worker ends when the main process ends, also when that was killed (``end_with_parent``).
- A worker has one thread for BLAS, one for OpenCV and one for the detector, and a low priority
  (``flopshot.workerprocess``, issue #582): the workers are the threads. The session function
  gives ``worker_detector()`` to the analysis.

With one process, the session function runs in the main process, with one BLAS thread too, but with
the usual priority and the usual threads of OpenCV and of the detector:

- The limit of BLAS gives the same results for each number of processes, and as in the live
  analysis: a matrix product of more than one thread can have other last bits, and a few results
  then have other last digits. The threads of OpenCV and of the detector change no result.
- The time of an analysis stays the time of one analysis with the full computer. The time of an
  analysis in a worker is a time under load: other programs can make it several times longer,
  because a worker has a low priority. Compare such times only if the computer did no other work.

Ctrl+C stops the session function in the main process at once. Only the record of a finished
session (the index, then the tables) holds Ctrl+C back until its end. Thus a session that is in
the index is also in the tables, for each number of processes.

The stop. After an error, or after Ctrl+C:

1. No other session starts.
2. The workers are stopped at once. The command does not wait for the sessions that run: one
   session can need some minutes. Their results are lost.
3. Each session that finished before the stop goes into the index and into the tables.

A session that was stopped is not in the index. Its folder in the work folder is not complete.
The next run finds no entry for it, removes the folder and makes the session again. The next run
uses the sessions of the index again.
"""

from __future__ import annotations

import multiprocessing
import sys
from collections.abc import Callable, Sequence
from concurrent.futures import FIRST_COMPLETED, Future, ProcessPoolExecutor, wait
from pathlib import Path
from typing import Any

from flopshot.benchmark.runner import BenchmarkError
from flopshot.blasthreads import one_blas_thread
from flopshot.storage.fileio import rename_with_retry, write_text_durable
from flopshot.workerprocess import (
    HoldCtrlC,
    SequentialDetector,
    end_with_parent,
    prepare_worker,
)

#: The exit status after Ctrl+C (as ``flopshot-analyse``).
EXIT_INTERRUPTED = 130
#: The main process waits for a result in steps of this time, and looks for Ctrl+C after each
#: step.
_WAIT_S = 0.5
#: The largest time to wait for the end of a stopped worker.
_STOP_S = 10.0
#: The largest time to try the rename of a table again (Windows: another program reads the file).
_RENAME_S = 2.0

Result = dict[str, Any]


def write_text_atomic(path: Path, text: str) -> None:
    """Write a table through a temporary file and a rename: a stop leaves the old file or the
    new file, not a part of a file."""
    tmp = path.with_name(path.name + ".tmp")
    try:
        write_text_durable(tmp, text)
        rename_with_retry(tmp, path, replace=True, budget_s=_RENAME_S)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


#: The detector of a worker process, else None (``worker_detector``).
_DETECTOR: SequentialDetector | None = None


def _init_worker() -> None:
    global _DETECTOR
    end_with_parent()
    prepare_worker()
    _DETECTOR = SequentialDetector()


def worker_detector() -> SequentialDetector | None:
    """The detector for the analysis of a session function: in a worker process the detector that
    examines the frames one after the other; in the main process None (the usual detector)."""
    return _DETECTOR


def _stop_workers(pool: ProcessPoolExecutor) -> None:
    """Stop the workers now. ``shutdown`` does not stop a task that runs; Python 3.14 has
    ``terminate_workers``."""
    processes = list((getattr(pool, "_processes", None) or {}).values())
    pool.shutdown(wait=False, cancel_futures=True)
    for p in processes:
        if p.is_alive():
            p.terminate()
    for p in processes:
        p.join(timeout=_STOP_S)


class _Recorder:
    """Writes the finished sessions: the index of the work folder, then the tables."""

    def __init__(self, work: Path, done: Callable[[Result], None]) -> None:
        self._work = work
        self._done = done
        self._open: Result | None = None

    def _index(self, r: Result) -> None:
        from flopshot.synth.sets.manifest import add_to_index

        if r["entry"] is not None:
            add_to_index(self._work, r["key"], r["entry"])

    def record(self, r: Result) -> None:
        self._open = r
        self._index(r)
        self._done(r)
        self._open = None

    def after_stop(self, prog: str, finished: Sequence[Result]) -> None:
        """Record the sessions that finished before the stop. The index comes first: it must
        get each session also when the tables cannot be written. An error here is printed; it
        does not hide the error that stopped the run."""
        # A stop during ``record``: the index possibly does not have that session. To write
        # the same entry again changes nothing. ``done`` is not called a second time.
        opened = [] if self._open is None else [self._open]
        try:
            for r in [*opened, *finished]:
                self._index(r)
            for r in finished:
                self._done(r)
        except (OSError, ValueError) as exc:
            print(f"{prog}: after the stop: {exc}", file=sys.stderr)


def _run_pool(
    prog: str,
    session: Callable[..., Result],
    calls: Sequence[tuple[Any, ...]],
    jobs: int,
    recorder: _Recorder,
    ctrl_c: HoldCtrlC,
) -> None:
    pool = ProcessPoolExecutor(
        max_workers=max(1, min(jobs, len(calls))),
        mp_context=multiprocessing.get_context("spawn"),
        initializer=_init_worker,
    )
    todo = iter(calls)
    # The sessions that a worker has, and the finished sessions that are not recorded.
    futures: set[Future[Result]] = set()
    try:
        while True:
            while len(futures) < jobs and (call := next(todo, None)) is not None:
                futures.add(pool.submit(session, *call))
            if not futures:
                break
            finished, _ = wait(futures, timeout=_WAIT_S, return_when=FIRST_COMPLETED)
            ctrl_c.check()
            for f in finished:
                r = f.result()
                futures.discard(f)
                recorder.record(r)
                ctrl_c.check()
    except BaseException:
        _stop_workers(pool)
        wait(futures, timeout=_STOP_S)
        recorder.after_stop(
            prog,
            [
                f.result()
                for f in futures
                if f.done() and not f.cancelled() and f.exception() is None
            ],
        )
        # Ctrl+C can also stop a worker that starts, before it ignores the signal. The reason of
        # the stop is then Ctrl+C, not the lost worker.
        ctrl_c.check()
        raise
    pool.shutdown(wait=True)


def run_sessions(
    prog: str,
    session: Callable[..., Result],
    calls: Sequence[tuple[Any, ...]],
    *,
    work: Path,
    jobs: int,
    done: Callable[[Result], None],
) -> int:
    """Call ``session(*call)`` for each of ``calls`` and record each result.

    ``session`` gives a dictionary with ``key`` and ``entry``: the key and the entry of the
    session for the index of ``work`` (``entry`` None: the index has the session already).
    ``done`` gets each result one time, in the main process, after the index has it. ``jobs``: 1
    runs the sessions in this process, one after the other; more: this number of workers.

    Gives the exit status: 0; 1 after an ``OSError``, a ``ValueError`` or a ``BenchmarkError``
    of a session or of ``done``; 130 after Ctrl+C. It prints the reason with the name ``prog``.
    Another exception goes to the caller, after the same stop.
    """
    recorder = _Recorder(work, done)
    try:
        if jobs == 1:
            try:
                with one_blas_thread():
                    for call in calls:
                        r = session(*call)
                        with HoldCtrlC() as ctrl_c:
                            recorder.record(r)
                        ctrl_c.check()
            except BaseException:
                recorder.after_stop(prog, [])
                raise
        else:
            with HoldCtrlC() as ctrl_c:
                _run_pool(prog, session, calls, jobs, recorder, ctrl_c)
    except (BenchmarkError, OSError, ValueError) as exc:
        print(f"{prog}: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print(
            f"{prog}: stopped by Ctrl+C. The same command continues the run.",
            file=sys.stderr,
        )
        return EXIT_INTERRUPTED
    return 0


__all__ = ["EXIT_INTERRUPTED", "run_sessions", "worker_detector", "write_text_atomic"]
