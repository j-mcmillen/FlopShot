"""The worker processes of the live analysis (issue #571; capture app design section 16.1).

The live analysis (``flopshot.core.analysis.LiveAnalysis``) gives the calculation of a shot to
two processes that stay for the session. Thus the calculation does not use the lock of the
Python interpreter of the app, which the camera threads need, and the two frames of a shot are
detected at the same time.

- The **main worker** does ``flopshot.analysis.pipeline.analyse_record``: all the steps of one
  shot. It also makes the warm-up of the spin step (``flopshot.analysis.spin.warm_up``) in a
  thread of its own.
- The **helper** only detects frames. The main worker gives it one frame after the other through
  a pipe between the two processes. At the same time the main worker calculates the flight fit,
  which does not need the detections, and then detects the other frames itself. The two take the
  next frame when they are ready, the frames with the most flashes first, thus this also operates
  for a stream window with many frames.

``AnalysisWorkers`` is the side of the app: one object for one pair of processes. The two
processes start and end together. When one of them stops, or does not answer in the time limit,
the pair is at its end (``WorkerLost``) and the caller makes a new one. The pair has no state of
a shot: only caches (the data of the spin step).

Rules:

- The processes have the start method ``spawn`` on each platform (the only method on Windows).
  This module imports only the standard library: a new process ignores Ctrl+C before it loads
  numpy and OpenCV. It never imports Qt.
- Each process uses one thread for BLAS and one for OpenCV: the two processes are the threads.
  The process of the app has more BLAS threads, thus the last bits of a result can be different
  there on some computers (``flopshot.blasthreads``).
- A worker ignores Ctrl+C (the console gives it to each process of the console). The app gets
  it and ends the session.
- **No worker stays alone.** The pair ends when the app closes its pipe (``stop``) and when the
  app calls ``kill``. A thread in each worker waits for the end of the app process: when the app
  stops suddenly, the worker ends at once, also in a calculation.
- **An answer belongs to its request.** Each request has a number, and its answer has the same
  number. After each error on the side of the app (also between the send and the receive, for
  example no memory) the pair is at its end: thus no answer stays in the pipe for the next shot.
- An error in the analysis is not a lost worker: ``analyse`` raises ``AnalysisFailed`` with the
  name and the text of the error. The worker continues.
- The log lines of the workers come with the answer, and the app gives them to its own log.
"""

from __future__ import annotations

import logging
import logging.handlers
import multiprocessing
import os
import signal
import sys
import threading
import time
import traceback
from collections import deque
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from multiprocessing.connection import Connection, wait
from multiprocessing.process import BaseProcess
from typing import Any

log = logging.getLogger(__name__)

#: The longest time from the start of a pair to its first answer (seconds). A new process loads
#: numpy, OpenCV and the analysis code.
START_LIMIT_S = 60.0
#: The longest time of the calculation of one shot (seconds). A shot needs some seconds
#: (the measured times: capture app design, section 7.1): only a worker that does not go on needs
#: more.
WORK_LIMIT_S = 60.0
#: The longest time of ``stop`` until the workers get no more time to end themselves (seconds).
STOP_LIMIT_S = 2.0

#: The time for the last message of the main worker (why it stops) after the end of a process.
_LAST_WORDS_S = 0.5

#: ``run(calculate)`` gives ``(result, extra)``. It runs in the main worker around the calculation
#: (the time test ``flopshot.runner.livetime``, and the tests). It must be picklable.
Run = Callable[[Callable[[], Any]], tuple[Any, Any]]


class WorkerLost(Exception):
    """The pair of processes cannot give the answer. The text tells why."""


class AnalysisFailed(Exception):
    """The analysis stopped with an error in a worker. ``name``: the class name of the error.
    The text is the text of the error. ``trace``: the traceback of the worker."""

    def __init__(self, name: str, text: str, trace: str = "") -> None:
        super().__init__(text)
        self.name = name
        self.trace = trace


class _WarmUpFailed(RuntimeError):
    """The warm-up of the spin step stopped with an error in the main worker."""


@dataclass(slots=True)
class Answer:
    """The answer of the main worker for one shot. ``cpu_s``: the processor time of the two
    workers. ``extra``: the second value of ``Run``. ``number``: the number of the request."""

    number: int = 0
    result: Any = None
    error: tuple[str, str, str] | None = None
    cpu_s: float = 0.0
    logs: list[logging.LogRecord] = field(default_factory=list)
    extra: Any = None


@dataclass(slots=True)
class _Detected:
    """The answer of the helper for one frame."""

    result: Any = None
    error: tuple[str, str, str] | None = None
    cpu_s: float = 0.0
    logs: list[logging.LogRecord] = field(default_factory=list)


@dataclass(slots=True)
class _Stopped:
    """The last message of a worker that stops because of an error outside the analysis."""

    text: str


_READY = "worker-started"
_WARM_UP = "warm up"


# ---------------------------------------------------------------- the processes


class _LogList(logging.handlers.QueueHandler):
    """The log lines of a worker, for the next answer. ``prepare`` of ``QueueHandler`` makes a
    record that can be pickled."""

    def __init__(self) -> None:
        super().__init__(None)  # type: ignore[arg-type]
        self._records: deque[logging.LogRecord] = deque(maxlen=1000)

    def enqueue(self, record: logging.LogRecord) -> None:
        self._records.append(record)

    def take(self) -> list[logging.LogRecord]:
        out = []
        while self._records:
            out.append(self._records.popleft())
        return out


def _begin(level: int) -> _LogList:
    """The first step of each worker process: before the load of the analysis code."""
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    parent = multiprocessing.parent_process()
    assert parent is not None

    def watch() -> None:
        wait([parent.sentinel])
        os._exit(1)

    threading.Thread(target=watch, name="parent-watch", daemon=True).start()
    logs = _LogList()
    root = logging.getLogger()
    root.addHandler(logs)
    root.setLevel(level)
    return logs


def _one_thread() -> None:
    """After the load of the analysis code: one thread for each calculation library."""
    import cv2

    from flopshot.blasthreads import limit_blas_threads

    cv2.setNumThreads(1)
    limit_blas_threads()


def _error(exc: BaseException) -> tuple[str, str, str]:
    if isinstance(exc, AnalysisFailed):  # from the helper
        return exc.name, str(exc), exc.trace
    return type(exc).__name__, str(exc), traceback.format_exc()


def _tell_stop(pipe: Connection) -> None:
    """In an ``except`` block: tell the other side why this process stops, then stop."""
    with suppress(OSError, ValueError):
        pipe.send(_Stopped(traceback.format_exc()))
    os._exit(1)


class _HelperLost(BaseException):
    """The helper does not answer. Not an ``Exception``: it is no error of the analysis."""


def _flashes(context: Any) -> int:
    """The number of the flashes of a frame."""
    return max(getattr(context, "stream_flashes", 0), getattr(context, "flash_count", 0))


class SharedDetector:
    """The detector of the main worker: ``ClassicDetector`` for the work of one shot in two
    processes. ``detect_frames`` of ``flopshot.analysis.pipeline`` calls ``detect_all``."""

    def __init__(self, detector: Any, helper: Connection, logs: _LogList | None = None) -> None:
        self._detector = detector
        self._helper = helper
        self._logs = logs
        self.name = detector.name
        self.version = detector.version
        #: The processor time of the helper (seconds) since the last ``take_cpu_s``.
        self._cpu_s = 0.0

    def take_cpu_s(self) -> float:
        cpu, self._cpu_s = self._cpu_s, 0.0
        return cpu

    def detect(self, image: Any, context: Any) -> Any:
        return self._detector.detect(image, context)

    def detect_all(
        self, work: Sequence[tuple[Any, Any]], beside: Callable[[], None] | None = None
    ) -> list[Any]:
        """The detections of each ``(image, context)``, in the sequence of ``work``. An error of
        a frame is raised after the end of all the frames: that of the first frame with one, as
        without the helper.

        ``beside``: work of the shot that does not need the detections (the flight fit). The main
        worker does it first, while the helper detects (issue #418). Its error is raised after
        those of the frames."""
        out: list[Any] = [None] * len(work)
        errors: dict[int, BaseException] = {}
        # A frame with more flashes needs more time: first, or one process waits at the end.
        todo = deque(sorted(range(len(work)), key=lambda k: -_flashes(work[k][1])))
        lost: list[str] = []

        def give_to_helper() -> None:
            try:
                while True:
                    try:
                        k = todo.popleft()
                    except IndexError:
                        return
                    self._helper.send(work[k])
                    answer = self._helper.recv()
                    if isinstance(answer, _Stopped):
                        lost.append(answer.text)
                        return
                    self._cpu_s += answer.cpu_s
                    if self._logs is not None:
                        for record in answer.logs:
                            self._logs.enqueue(record)
                    if answer.error is not None:
                        errors[k] = AnalysisFailed(*answer.error)
                    out[k] = answer.result
            except Exception:
                lost.append(traceback.format_exc())

        thread = None
        if len(work) > (beside is None):
            thread = threading.Thread(target=give_to_helper, name="helper", daemon=True)
            thread.start()
        if beside is not None:
            try:
                beside()
            except Exception as exc:
                errors[len(work)] = exc
        while not lost:
            try:
                k = todo.popleft()
            except IndexError:
                break
            try:
                out[k] = self._detector.detect(*work[k])
            except Exception as exc:
                errors[k] = exc
        if thread is not None:
            thread.join()
        if lost:
            raise _HelperLost(lost[0])
        if errors:
            raise errors[min(errors)]
        return out


def helper_process(main: Connection, level: int) -> None:
    """The helper: detects each frame that comes, until the main worker closes the pipe."""
    try:
        logs = _begin(level)
        from flopshot.analysis.detect import ClassicDetector

        _one_thread()
        detector = ClassicDetector()
        while True:
            try:
                image, context = main.recv()
            except (EOFError, OSError):
                os._exit(0)
            answer = _Detected()
            cpu = time.process_time()
            try:
                answer.result = detector.detect(image, context)
            except Exception as exc:
                answer.error = _error(exc)
            answer.cpu_s = time.process_time() - cpu
            answer.logs = logs.take()
            main.send(answer)
    except BaseException:
        _tell_stop(main)


def main_process(app: Connection, warm: Connection, helper: Connection, level: int) -> None:
    """The main worker: the analysis of each input that comes, until the app closes the pipe."""
    try:
        logs = _begin(level)
        from flopshot.analysis import pipeline
        from flopshot.analysis.detect import ClassicDetector

        _one_thread()
        detector = SharedDetector(ClassicDetector(), helper, logs)
        threading.Thread(target=_warm_up, args=(warm,), name="spin-warm-up", daemon=True).start()
        app.send(_READY)
        while True:
            try:
                number, inp, run = app.recv()
            except (EOFError, OSError):
                os._exit(0)
            answer = Answer(number)

            def calculate(inp: Any = inp) -> Any:
                return pipeline.analyse_record(inp, detector)

            cpu = time.process_time()
            try:
                if run is None:
                    answer.result = calculate()
                else:
                    answer.result, answer.extra = run(calculate)
            except Exception as exc:
                answer.error = _error(exc)
            answer.cpu_s = time.process_time() - cpu + detector.take_cpu_s()
            answer.logs = logs.take()
            app.send(answer)
    except BaseException:
        _tell_stop(app)


def _warm_up(pipe: Connection) -> None:
    """The thread of the main worker for the warm-up of the spin step. A shot does not wait for
    it (``flopshot.analysis.spin.warm_up`` has the lock for a marked shot). The answer is the
    seconds, or ``_Stopped`` with the error: the spin step then makes the data itself."""
    while True:
        try:
            pipe.recv()
        except (EOFError, OSError):
            return
        try:
            from flopshot.analysis.spin import warm_up

            answer: object = warm_up()
        except Exception:
            answer = _Stopped(traceback.format_exc())
        try:
            pipe.send(answer)
        except (OSError, ValueError):
            return


# ---------------------------------------------------------------- the side of the app


@contextmanager
def _without_ctrl_c() -> Iterator[None]:
    """A process that starts in the block does not get Ctrl+C (Linux, macOS): a new process has
    the blocked signals of the thread that starts it. Without it, a Ctrl+C in the start of the
    interpreter prints a traceback. Windows has no such setting: there the time from the start
    of the interpreter to ``_begin`` stays open."""
    if sys.platform == "win32":
        yield
        return
    from multiprocessing import resource_tracker

    # The first start of a process starts this process of Python, and that removes the block.
    resource_tracker.ensure_running()
    before = signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGINT})
    try:
        yield
    finally:
        signal.pthread_sigmask(signal.SIG_SETMASK, before)


class AnalysisWorkers:
    """One pair of worker processes (see the module text).

    One thread calls ``start``, ``analyse`` and ``stop`` (the analysis thread). ``warm_up`` is
    for one other thread, ``kill`` for each thread. ``targets``: the functions of the two
    processes (the tests)."""

    def __init__(
        self,
        *,
        start_limit_s: float = START_LIMIT_S,
        work_limit_s: float = WORK_LIMIT_S,
        targets: tuple[Callable[..., None], Callable[..., None]] = (main_process, helper_process),
    ) -> None:
        self.start_limit_s = start_limit_s
        self.work_limit_s = work_limit_s
        self._targets = targets
        self._lock = threading.Lock()
        self._processes: list[BaseProcess] = []
        self._app: Connection | None = None
        self._warm: Connection | None = None
        self._started = threading.Event()  # also after a start that failed
        self._start_time = 0.0
        self._ready = False
        self._killed = False
        self._number = 0  # of the last request
        self._warm_lock = threading.Lock()  # one user of the pipe ``_warm`` at a time

    @property
    def pids(self) -> list[int]:
        """The process identifiers of the main worker and of the helper."""
        return [p.pid for p in self._processes if p.pid is not None]

    def start(self) -> None:
        """Start the two processes. Does not wait until they are ready (``analyse`` does)."""
        context = multiprocessing.get_context("spawn")
        level = logging.getLogger().getEffectiveLevel()
        ends: list[Connection] = []
        started: list[BaseProcess] = []
        self._start_time = time.monotonic()
        try:
            self._app, app = context.Pipe()
            ends.append(app)
            self._warm, warm = context.Pipe()
            ends.append(warm)
            to_helper, to_main = context.Pipe()
            ends += [to_helper, to_main]
            main, helper = self._targets
            processes = [
                context.Process(
                    target=main,
                    args=(app, warm, to_helper, level),
                    name="flopshot-analysis",
                    daemon=True,
                ),
                context.Process(
                    target=helper, args=(to_main, level), name="flopshot-detector", daemon=True
                ),
            ]
            with _without_ctrl_c():
                for process in processes:
                    process.start()
                    started.append(process)
        finally:
            # Only the workers have these ends: the end of a worker then closes its pipes.
            for end in ends:
                end.close()
            with self._lock:
                self._processes = started
                killed = self._killed
            self._started.set()
            if killed or len(started) < 2:
                self.kill()

    def analyse(self, inp: Any, run: Run | None = None) -> Answer:
        """The analysis of one shot (``flopshot.analysis.types.AnalysisInput``) in the workers.
        Raises ``AnalysisFailed`` for an error of the analysis. Raises ``WorkerLost`` when the
        pair gives no answer, and for each error on this side (for example an input that cannot
        be pickled, or no memory): the pair is then at its end."""
        try:
            answer = self._answer(inp, run)
        except WorkerLost:
            raise
        except Exception as exc:
            # An answer can be on its way: this pair must not get one more request.
            self.kill()
            log.warning("live analysis: an error in the app with a worker process", exc_info=True)
            raise WorkerLost(f"an error in the app: {type(exc).__name__}: {exc}") from exc
        if answer.error is not None:
            raise AnalysisFailed(*answer.error)
        return answer

    def _answer(self, inp: Any, run: Run | None) -> Answer:
        if not self._ready:
            left = self._start_time + self.start_limit_s - time.monotonic()
            message = self._exchange(None, max(0.1, left), "did not start")
            if message != _READY:
                self.kill()
                raise WorkerLost("its first message is not correct")
            self._ready = True
        self._number += 1
        request = (self._number, inp, run)
        answer = self._exchange(request, self.work_limit_s, "gave no answer")
        if not isinstance(answer, Answer) or answer.number != self._number:
            self.kill()
            raise WorkerLost("its answer does not belong to the request")
        for record in answer.logs:
            logger = logging.getLogger(record.name)
            if logger.isEnabledFor(record.levelno):
                logger.handle(record)
        return answer

    def _exchange(self, request: object, limit_s: float, what: str) -> object:
        """Send ``request`` (None: nothing) and wait for one message. The timer kills the
        workers at the limit: that also ends a ``send`` or a ``recv`` that waits. An error that
        is not ``WorkerLost``: ``analyse`` stops the pair."""
        app = self._app
        if self._killed or app is None:
            raise WorkerLost("it was stopped")
        late = threading.Event()

        def too_late() -> None:
            late.set()
            self.kill()

        timer = threading.Timer(limit_s, too_late)
        timer.daemon = True
        message: object = None
        reason = "it stopped"
        try:
            timer.start()
            if request is not None:
                app.send(request)
            # The end of a process is also examined: on Windows a pipe can stay open after it.
            if app in wait([app, *(p.sentinel for p in self._processes)]):
                message = app.recv()
            else:
                if app.poll(_LAST_WORDS_S):
                    message = app.recv()
                    if not isinstance(message, _Stopped):  # the pair is not complete
                        message = None
        except (EOFError, OSError) as exc:
            if not self._killed:  # else the app stopped it: no news
                log.info(
                    "a worker process of the live analysis closed its pipe: %s", type(exc).__name__
                )
        finally:
            timer.cancel()
        if message is not None and not isinstance(message, _Stopped):
            return message
        if late.is_set():
            reason = f"it {what} in {limit_s:.0f} s"
        elif isinstance(message, _Stopped):
            lines = message.text.strip().splitlines()
            log.warning("a worker process of the live analysis stopped:\n%s", message.text)
            reason = f"it stopped with an error ({lines[-1] if lines else 'no text'})"
        self.kill()
        raise WorkerLost(reason)

    def warm_up(self) -> float:
        """Make the data of the spin step in the main worker (``spin.warm_up``), and wait for
        it. Returns its seconds there. Raises ``WorkerLost`` if the pair ends before.

        Another error (for example no memory) closes the pipe of the warm-up: an answer that
        was not read must not be the answer of a later call. The pair continues with the shots:
        they have a pipe of their own."""
        self._started.wait()
        with self._warm_lock:
            try:
                return self._warm_answer()
            except (WorkerLost, _WarmUpFailed):
                raise
            except Exception:
                pipe, self._warm = self._warm, None
                if pipe is not None:
                    pipe.close()
                raise

    def _warm_answer(self) -> float:
        pipe = self._warm
        with self._lock:
            waits = [p.sentinel for p in self._processes]
        if pipe is None or not waits:
            raise WorkerLost("it did not start, or its warm-up failed before")
        try:
            pipe.send(_WARM_UP)
            if pipe in wait([pipe, *waits]):
                answer = pipe.recv()
                if isinstance(answer, _Stopped):
                    raise _WarmUpFailed(f"the warm-up stopped with an error:\n{answer.text}")
                return float(answer)
        except (EOFError, OSError):
            pass
        raise WorkerLost("it stopped during the warm-up")

    def kill(self) -> None:
        """Stop the two processes now (each thread can call it). Does not wait."""
        with self._lock:
            self._killed = True
            for process in self._processes:
                process.kill()

    def stop(self) -> None:
        """End the two processes and wait for their end: a worker without work ends when its
        pipe closes. After ``STOP_LIMIT_S`` they are killed."""
        if self._app is not None:
            self._app.close()
            self._app = None
        end = time.monotonic() + STOP_LIMIT_S
        for process in self._processes:
            process.join(max(0.0, end - time.monotonic()))
        self.kill()
        for process in self._processes:
            process.join(STOP_LIMIT_S)


__all__ = [
    "START_LIMIT_S",
    "WORK_LIMIT_S",
    "AnalysisFailed",
    "AnalysisWorkers",
    "Answer",
    "Run",
    "SharedDetector",
    "WorkerLost",
]
