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
- A worker ignores Ctrl+C: the main process gets it and stops the workers.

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
import signal
import sys
from collections.abc import Callable, Sequence
from concurrent.futures import FIRST_COMPLETED, Future, ProcessPoolExecutor, wait
from pathlib import Path
from typing import Any

from flopshot.benchmark.runner import BenchmarkError

#: The exit status after Ctrl+C (as ``flopshot-analyse``).
EXIT_INTERRUPTED = 130
#: The main process waits for a result in steps of this time. On Windows, Ctrl+C does not end a
#: wait without a time limit.
_WAIT_S = 0.5
#: The largest time to wait for the end of a stopped worker.
_STOP_S = 10.0

Result = dict[str, Any]


def _init_worker() -> None:
    # The main process gets Ctrl+C and stops the workers.
    signal.signal(signal.SIGINT, signal.SIG_IGN)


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
            for f in finished:
                r = f.result()
                futures.discard(f)
                recorder.record(r)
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
                for call in calls:
                    recorder.record(session(*call))
            except BaseException:
                recorder.after_stop(prog, [])
                raise
        else:
            _run_pool(prog, session, calls, jobs, recorder)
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


__all__ = ["EXIT_INTERRUPTED", "run_sessions"]
