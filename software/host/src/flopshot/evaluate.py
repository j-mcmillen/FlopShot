"""The analysis of many shot records in more than one process, and the command
``flopshot-evaluate`` (issue #582).

    flopshot-evaluate <folder>... [--records 3-10] [--function <file.py>:<name>] [--out <file>]
                      [--jobs N] [--calibration auto|real|synthetic|none]
                      [--no-stored-detections] [--normal-priority]

It is for the comparison of variants of the analysis on many records. The workers use the computer
well (``flopshot.workerprocess``): one thread for each process, a low priority, and the detections
of an earlier evaluation again (``flopshot.analysis.detectstore``). For the check of the targets
use the benchmarks: they compare with the truth and store no detections.

In Python (the start method of the workers is ``spawn``: a script needs the ``__main__`` block)::

    from flopshot.evaluate import evaluate, find_records

    def speed(inp, detector):
        return analyse_record(inp, detector).quality.values["ball_speed_mps"].value

    if __name__ == "__main__":
        for r in evaluate(find_records([folder]), speed).results:
            print(r.session, r.record, r.value, r.error)

The function. ``function(inp, detector)`` runs in a worker, one time for each record. ``inp`` is the
``AnalysisInput`` of the record (``flopshot.analysis.record_input``, as for ``flopshot-analyse``),
``detector`` the detector for ``analyse_record``. Its result must be plain data (numbers, texts,
lists, dictionaries). It must be a function of a module or of a file, not a lambda or a local
function. The default ``usual_values`` gives the fields of ``analysis.json`` that come from the
analysis.

Rules:

- The sequence of the results is the sequence of ``records``, for each number of workers.
- An error in one record is a result with the text of the error (``RecordResult.error``). This is
  also true for a worker that ends in a record (for example a fault of a compiled library): a new
  worker does the next records.
- A worker that ends before its first record, or a function that cannot be loaded, stops the
  evaluation with ``EvaluationError``: each new worker would do the same.
- Ctrl+C, and each error of the caller, stops the workers at once. When the main process is
  killed, its workers end.
- It writes nothing into the sessions and takes no session lock. It does not read the shot data of
  ``truth.json``: only the synthetic calibration reads the rig and the geometry from it, as for
  ``flopshot-analyse``.
- Two evaluations at the same time divide the computer: the system does that. There is no lock.
"""

from __future__ import annotations

import argparse
import functools
import importlib
import importlib.util
import multiprocessing
import os
import pickle
import sys
import time
import traceback
from collections import deque
from collections.abc import Callable, Container, Iterable, Sequence
from contextlib import suppress
from dataclasses import dataclass, field
from multiprocessing.connection import Connection, wait
from multiprocessing.process import BaseProcess
from pathlib import Path
from typing import Any

from flopshot.storage import names
from flopshot.storage.fileio import json_line
from flopshot.storage.reader import list_records
from flopshot.workerprocess import (
    HoldCtrlC,
    SequentialDetector,
    end_with_parent,
    prepare_worker,
    start_without_ctrl_c,
)

PROG = "flopshot-evaluate"

#: The largest number of workers on Windows: one wait there can have at most 63 pipes. This is
#: also the limit of ``ProcessPoolExecutor``.
WINDOWS_JOBS_MAX = 61
#: The main process looks for Ctrl+C and for workers that ended after this time (seconds).
_WAIT_S = 0.5
#: The time for the end of a worker without work, then it is killed (seconds).
_STOP_S = 5.0
#: The command writes a line about the progress after this time (seconds).
_PROGRESS_S = 15.0

EXIT_OK = 0
EXIT_RECORD_ERROR = 1
EXIT_BAD_ARGUMENT = 2
EXIT_NOT_POSSIBLE = 3
EXIT_INTERRUPTED = 130

#: ``function(inp, detector)``, see the module text.
Function = Callable[[Any, Any], Any]


class EvaluationError(RuntimeError):
    """The evaluation is not possible. The text tells why."""


@dataclass(slots=True)
class RecordResult:
    """The result of one record. ``error``: None, or the text of the error (``value`` is then
    None). ``trace``: the traceback of the error in the worker, if there is one. ``cpu_s``: the
    processor time of the record, with the read of its files."""

    session: str
    record: int
    folder: Path
    value: Any = None
    error: str | None = None
    trace: str = ""
    cpu_s: float = 0.0


@dataclass(slots=True)
class Evaluation:
    """The results of ``evaluate``, in the sequence of the records. ``wall_s``: the time from the
    start of the workers to the last result. ``detections_stored``, ``detections_made``: the
    frames whose detections came from the store, and the frames that were detected (0 and 0
    without the store)."""

    results: list[RecordResult] = field(default_factory=list)
    jobs: int = 0
    wall_s: float = 0.0
    detections_stored: int = 0
    detections_made: int = 0

    @property
    def errors(self) -> list[RecordResult]:
        return [r for r in self.results if r.error is not None]

    def text(self) -> str:
        n = len(self.results)
        cpu_s = sum(r.cpu_s for r in self.results)
        rate = n / self.wall_s if self.wall_s > 0 else 0.0
        text = (
            f"{n} shots in {self.wall_s:.1f} s with {self.jobs} worker(s): {rate:.2f} shots/s, "
            f"processor time for a shot {1000 * cpu_s / max(1, n):.0f} ms. "
            f"{len(self.errors)} with an error."
        )
        if self.detections_stored or self.detections_made:
            text += (
                f" Detections of {self.detections_stored} frames from the store, "
                f"{self.detections_made} frames detected."
            )
        return text


def default_jobs() -> int:
    """The number of processors that this process can use."""
    return _limited(os.process_cpu_count() or 1)


def _limited(jobs: int) -> int:
    return min(jobs, WINDOWS_JOBS_MAX) if sys.platform == "win32" else jobs


# ---------------------------------------------------------------- the records


def find_records(folders: Iterable[Path], numbers: Container[int] | None = None) -> list[Path]:
    """The folders of the shot records in ``folders``: a session, or a folder with sessions at
    any depth. ``numbers``: only these record numbers. The sequence: that of ``folders``, then the
    path of the session, then the record number. A ``.partial`` folder and a missed shot do not
    count. ``EvaluationError`` for a folder without a session."""
    out: list[Path] = []
    seen: set[Path] = set()
    for folder in folders:
        sessions = _sessions(Path(folder))
        if not sessions:
            raise EvaluationError(f"{folder}: no session folder (no {names.SESSION_JSON})")
        for session in sessions:
            if session.resolve() in seen:
                continue
            seen.add(session.resolve())
            out += [
                ref.path
                for ref in list_records(session)
                if ref.kind == names.SHOT and (numbers is None or ref.number in numbers)
            ]
    return out


def _sessions(folder: Path) -> list[Path]:
    found: list[Path] = []
    for here, below, files in os.walk(folder):
        if names.SESSION_JSON in files:
            found.append(Path(here))
            below.clear()  # there is no session in a session
        else:
            below[:] = [name for name in below if not name.endswith(names.PARTIAL_SUFFIX)]
    return sorted(found)


# ---------------------------------------------------------------- the worker


@functools.cache
def _app() -> Any:
    from flopshot.storage.model import AppInfo

    return AppInfo.current()


#: The fields of ``analysis.json`` that do not come from the analysis of the record.
_NOT_OF_THE_ANALYSIS = frozenset(
    {"format", "format_version", "record", "session_id", "run", "origin", "created_utc", "app"}
)


def usual_values(inp: Any, detector: Any) -> dict[str, Any]:
    """The default function: ``analyse_record``, and the fields of ``analysis.json`` that come
    from the analysis (shot record format, section 12.3). The time of the calculation is None:
    the results of two evaluations of the same code are equal."""
    from flopshot.analysis.pipeline import analyse_record
    from flopshot.analysis.result import to_json
    from flopshot.storage.results import ORIGIN_REPLAY

    obj = to_json(
        analyse_record(inp, detector),
        1,
        ORIGIN_REPLAY,
        record_number=inp.record.number,
        session_id=inp.record.session_id,
        created_utc="",
        app=_app(),
        clock=inp.record.clock,
        radar=inp.radar,
    )
    return {k: v for k, v in obj.items() if k not in _NOT_OF_THE_ANALYSIS}


def load_function(name: str) -> Function:
    """The function ``<file.py>:<name>`` or ``<module>:<name>``. The folder of the file is added
    at the end of ``sys.path``: the file can import its neighbours."""
    place, _, attribute = name.rpartition(":")
    if not place or not attribute:
        raise ValueError(f"{name!r}: give <file.py>:<function> or <module>:<function>")
    if place.endswith(".py"):
        path = Path(place).resolve()
        spec = importlib.util.spec_from_file_location(f"flopshot_evaluate_{path.stem}", path)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module  # a dataclass in the file needs it
        if str(path.parent) not in sys.path:
            sys.path.append(str(path.parent))
        spec.loader.exec_module(module)
    else:
        module = importlib.import_module(place)
    function = getattr(module, attribute, None)
    if not callable(function):
        raise ValueError(f"{place} has no function {attribute}")
    return function


@dataclass(frozen=True, slots=True)
class _Options:
    """What a worker gets at its start. ``function``: a name for ``load_function``, or the bytes
    of the pickled function."""

    function: str | bytes
    calibration: str
    stored_detections: bool
    low_priority: bool


@dataclass(slots=True)
class _Answer:
    """The answer of a worker for one record. ``value``: the bytes of the pickled value: an object
    that the main process cannot load is then an error of this record only."""

    value: bytes = b""
    error: str | None = None
    trace: str = ""
    cpu_s: float = 0.0
    detections_stored: int = 0
    detections_made: int = 0


@dataclass(slots=True)
class _Started:
    """The first message of a worker. ``error``: why it cannot work, else None."""

    error: str | None = None


def _make_detector(stored: bool) -> Any:
    if not stored:
        return SequentialDetector()
    from flopshot.analysis.detectstore import StoredDetector

    return StoredDetector()


class _Work:
    """The work of a worker process. It keeps the data of the last session."""

    def __init__(self, options: _Options) -> None:
        self._calibration = options.calibration
        self._detector = _make_detector(options.stored_detections)
        f = options.function
        self._function = load_function(f) if isinstance(f, str) else pickle.loads(f)
        self._session: tuple[Path, Any, Any] | None = None

    def _input(self, folder: Path) -> Any:
        from flopshot.analysis.cli import select_calibration
        from flopshot.analysis.pipeline import record_input
        from flopshot.storage.reader import read_session, read_shot

        session = folder.parent.parent  # <session>/records/<record>
        if self._session is None or self._session[0] != session:
            data = read_session(session)
            choice = select_calibration(self._calibration, data)
            self._session = (session, data, choice.provider)
        _, data, provider = self._session
        return record_input(data, folder, read_shot(folder), provider)

    def one(self, folder: Path) -> _Answer:
        answer = _Answer()
        stored, made = self._counts()
        cpu = time.process_time()
        try:
            answer.value = pickle.dumps(self._function(self._input(folder), self._detector))
        except (Exception, SystemExit) as exc:
            answer.error = f"{type(exc).__name__}: {exc}"
            answer.trace = traceback.format_exc()
        answer.cpu_s = time.process_time() - cpu
        now = self._counts()
        answer.detections_stored, answer.detections_made = now[0] - stored, now[1] - made
        return answer

    def _counts(self) -> tuple[int, int]:
        return getattr(self._detector, "hits", 0), getattr(self._detector, "misses", 0)


def _worker(pipe: Connection, options: _Options) -> None:
    """A worker process: one answer for each record folder, until the main process closes the
    pipe."""
    end_with_parent()
    try:
        prepare_worker(low_priority=options.low_priority)
        work = _Work(options)
        # The file of the function can load one more library with BLAS threads.
        from flopshot.blasthreads import limit_blas_threads

        limit_blas_threads()
    except (Exception, SystemExit):
        pipe.send(_Started(traceback.format_exc()))
        return
    pipe.send(_Started())
    while True:
        try:
            folder = pipe.recv()
        except (EOFError, OSError):
            return
        pipe.send(work.one(folder))


# ---------------------------------------------------------------- the main process


@dataclass(slots=True, eq=False)
class _Worker:
    process: BaseProcess
    pipe: Connection
    started: bool = False
    #: The index of the record that it has now.
    task: int | None = None

    def has_message(self) -> bool:
        try:
            return self.pipe.poll()
        except OSError:
            return False

    def end(self, *, kill: bool) -> None:
        self.pipe.close()  # a worker without work ends
        if kill:
            self.process.kill()
        self.process.join(_STOP_S)
        if self.process.is_alive():
            self.process.kill()
            self.process.join(_STOP_S)


def _start_worker(options: _Options) -> _Worker:
    context = multiprocessing.get_context("spawn")
    mine, other = context.Pipe()
    process = context.Process(
        target=_worker, args=(other, options), name="flopshot-evaluate", daemon=True
    )
    try:
        with start_without_ctrl_c():
            process.start()
    except BaseException:
        mine.close()
        raise
    finally:
        other.close()  # only the worker has this end: the end of the worker closes the pipe
    return _Worker(process, mine)


def evaluate(
    records: Iterable[Path],
    function: Function | str | None = None,
    *,
    jobs: int | None = None,
    calibration: str = "auto",
    stored_detections: bool = True,
    low_priority: bool = True,
    done: Callable[[int, RecordResult], None] | None = None,
) -> Evaluation:
    """Call ``function`` for each of ``records`` in worker processes (see the module text).

    ``records``: the folders of shot records (``find_records``). ``function``: a function of a
    module, a name for ``load_function``, or None (``usual_values``). ``jobs``: the number of
    workers (None: ``default_jobs()``), at most the number of records. ``calibration``: as the
    option of ``flopshot-analyse``. ``done``: gets the index and the result of each record when it
    is complete, in the main process, in the sequence of the ends.

    ``ValueError`` for a bad argument, ``EvaluationError`` when the workers cannot work."""
    from flopshot.analysis.cli import CALIBRATIONS

    if calibration not in CALIBRATIONS:
        raise ValueError(f"unknown calibration {calibration!r}: give {', '.join(CALIBRATIONS)}")
    if jobs is not None and jobs < 1:
        raise ValueError("the number of workers must be 1 or more")
    if function is None:
        function = usual_values
    if not isinstance(function, str):
        try:
            function_data: str | bytes = pickle.dumps(function)
        except (pickle.PicklingError, AttributeError, TypeError) as exc:
            raise ValueError(
                f"a worker cannot load {function!r}: give a function of a module, not a lambda "
                "or a local function"
            ) from exc
    else:
        function_data = function
    options = _Options(function_data, calibration, stored_detections, low_priority)
    folders = [Path(os.path.abspath(r)) for r in records]
    results: list[RecordResult] = []
    for folder in folders:
        parsed = names.parse_record_folder(folder.name)
        if parsed is None or parsed.partial or parsed.kind != names.SHOT:
            raise ValueError(f"{folder}: not the folder of a shot record")
        results.append(RecordResult(folder.parent.parent.name, parsed.number, folder))
    jobs = min(_limited(jobs) if jobs else default_jobs(), len(results))
    out = Evaluation(results, jobs)
    with HoldCtrlC() as ctrl_c:
        _run(out, options, done or (lambda _index, _result: None), ctrl_c)
    return out


def _run(
    out: Evaluation,
    options: _Options,
    done: Callable[[int, RecordResult], None],
    ctrl_c: HoldCtrlC,
) -> None:
    start = time.perf_counter()
    results = out.results
    todo = deque(range(len(results)))
    left = len(results)
    workers: list[_Worker] = []
    kill = True
    try:
        while left:
            ctrl_c.check()
            while len(workers) < min(out.jobs, left):
                workers.append(_start_worker(options))
            ready = wait([w.pipe for w in workers], timeout=_WAIT_S)
            for w in list(workers):
                message = None
                if w.pipe in ready:
                    with suppress(EOFError, OSError):
                        message = w.pipe.recv()
                # On Windows a pipe can stay open after the end of its process.
                elif w.process.is_alive() or w.has_message():
                    continue
                task, w.task = w.task, None
                if message is None:  # the worker ended
                    workers.remove(w)
                    w.end(kill=False)
                    code = w.process.exitcode
                    if not w.started:
                        raise EvaluationError(
                            f"a worker process ended at its start (exit code {code}). A script "
                            'that calls evaluate() needs the block if __name__ == "__main__":'
                        )
                    if task is None:
                        continue
                    message = _Answer(
                        error=f"the worker process ended in this record (exit code {code})"
                    )
                if isinstance(message, _Started):
                    if message.error is not None:
                        raise EvaluationError(f"a worker cannot start:\n{message.error.rstrip()}")
                    w.started = True
                else:
                    assert task is not None
                    _take(out, results[task], message)
                    left -= 1
                    done(task, results[task])
                if w in workers and todo:
                    w.task = todo.popleft()
                    with suppress(OSError):  # the worker ended: the next ``recv`` tells it
                        w.pipe.send(results[w.task].folder)
        kill = False
        out.wall_s = time.perf_counter() - start  # without the end of the workers
    finally:
        for w in workers:
            if kill:
                w.process.kill()
            else:
                w.pipe.close()
        for w in workers:
            w.end(kill=kill)


def _take(out: Evaluation, result: RecordResult, answer: _Answer) -> None:
    result.error, result.trace, result.cpu_s = answer.error, answer.trace, answer.cpu_s
    out.detections_stored += answer.detections_stored
    out.detections_made += answer.detections_made
    if answer.error is None:
        try:
            result.value = pickle.loads(answer.value)
        except Exception as exc:
            result.error = f"the value is not plain data: {type(exc).__name__}: {exc}"


# ---------------------------------------------------------------- the command


def result_line(r: RecordResult) -> str:
    """The JSON line of a result. A value that JSON cannot show is an error of the record."""
    head = {"session": r.session, "record": r.record, "folder": str(r.folder)}
    if r.error is None:
        try:
            return json_line({**head, "error": None, "value": r.value})
        except (TypeError, ValueError) as exc:
            r.value, r.error = None, f"the value is not plain data: {exc}"
    return json_line({**head, "error": r.error, "value": None})


def build_parser() -> argparse.ArgumentParser:
    from flopshot.analysis.cli import CALIBRATION_AUTO, CALIBRATIONS, parse_records

    def selection(text: str) -> Any:
        try:
            return parse_records(text)
        except ValueError as exc:
            raise argparse.ArgumentTypeError(str(exc)) from exc

    p = argparse.ArgumentParser(
        prog=PROG,
        description="Do the analysis, or a function of your own, on many shot records in more "
        "than one process. It writes one JSON line for each record and nothing into the sessions.",
    )
    p.add_argument("folders", nargs="+", type=Path, help="a session, or a folder with sessions")
    p.add_argument(
        "--records",
        type=selection,
        default=None,
        help="only these record numbers of each session, for example 3-10 or 1,4,7-9 (all)",
    )
    p.add_argument(
        "--function",
        default=None,
        help="<file.py>:<name> or <module>:<name>: name(inp, detector) is called for each record "
        "and gives plain data (the values of the usual analysis)",
    )
    p.add_argument(
        "--out",
        type=Path,
        default=None,
        help="the file for the JSON lines (without it: the standard output)",
    )
    p.add_argument(
        "--jobs", type=int, default=None, help="the number of worker processes (all processors)"
    )
    p.add_argument(
        "--calibration",
        choices=CALIBRATIONS,
        default=CALIBRATION_AUTO,
        help="as the option of flopshot-analyse (auto)",
    )
    p.add_argument(
        "--no-stored-detections",
        dest="stored_detections",
        action="store_false",
        help="detect each frame again: do not use the detections of an earlier evaluation, and "
        "store none",
    )
    p.add_argument(
        "--normal-priority",
        action="store_true",
        help="the workers get the usual priority (a low priority: other programs come first)",
    )
    return p


def _write(out: Path | None, results: Iterable[RecordResult]) -> None:
    text = "".join(result_line(r) + "\n" for r in results)
    if out is None:
        sys.stdout.write(text)
        sys.stdout.flush()
        return
    from flopshot.benchmark.sessionrun import write_text_atomic

    out.parent.mkdir(parents=True, exist_ok=True)
    write_text_atomic(out, text)


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    def fault(text: object, status: int) -> int:
        print(f"{PROG}: {text}", file=sys.stderr)
        return status

    finished: dict[int, RecordResult] = {}
    try:
        records = find_records(args.folders, args.records)
        if not records:
            return fault("no shot record is selected", EXIT_NOT_POSSIBLE)
        if args.out is not None:
            place = args.out.resolve()
            if any(r.parent.parent.resolve() in place.parents for r in records):
                return fault("--out is in a session: give another folder", EXIT_BAD_ARGUMENT)
        next_line = time.monotonic() + _PROGRESS_S

        def done(index: int, result: RecordResult) -> None:
            nonlocal next_line
            finished[index] = result
            if time.monotonic() >= next_line:
                next_line = time.monotonic() + _PROGRESS_S
                print(f"{len(finished)} of {len(records)} records", file=sys.stderr, flush=True)

        run = evaluate(
            records,
            args.function,
            jobs=args.jobs,
            calibration=args.calibration,
            stored_detections=args.stored_detections,
            low_priority=not args.normal_priority,
            done=done,
        )
        _write(args.out, run.results)
    except KeyboardInterrupt:
        # A file of a complete evaluation does not change.
        part = None if args.out is None else args.out.with_name(args.out.name + ".partial")
        if finished:
            _write(part, [finished[i] for i in sorted(finished)])
        where = f": {part}" if part is not None and finished else ""
        return fault(
            f"stopped by Ctrl+C. {len(finished)} records are complete{where}", EXIT_INTERRUPTED
        )
    except EvaluationError as exc:
        return fault(exc, EXIT_NOT_POSSIBLE)
    except ValueError as exc:
        return fault(exc, EXIT_BAD_ARGUMENT)
    except OSError as exc:
        return fault(f"a file cannot be read or written: {exc}", EXIT_NOT_POSSIBLE)
    first = next(iter(run.errors), None)
    if first is not None:
        print(
            f"{PROG}: the first error, {first.session} record {first.record:04d}: "
            f"{first.trace.rstrip() or first.error}",
            file=sys.stderr,
        )
    print(run.text(), file=sys.stderr if args.out is None else sys.stdout)
    return EXIT_RECORD_ERROR if run.errors else EXIT_OK


__all__ = [
    "Evaluation",
    "EvaluationError",
    "RecordResult",
    "default_jobs",
    "evaluate",
    "find_records",
    "load_function",
    "result_line",
    "usual_values",
]


if __name__ == "__main__":
    raise SystemExit(main())
