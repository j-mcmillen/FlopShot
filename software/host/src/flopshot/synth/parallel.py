"""Renders in worker processes: more processor cores for the synthetic sessions and the shot sets.

The renderer is NumPy code on one processor core (``flopshot.synth.render``). The owner decided:
no GPU. Many renders of a session are independent: each record has its own scene and its own
noise seed, and each camera of a record has its own noise generator (``camera_rng``). Thus a
``RenderPool`` renders them in worker processes, at the same time.

The unit of work is one camera of one record (``CameraTask``): ``Renderer.render_electrons``,
then ``expose`` with the noise generator of the camera. This is the work of ``render_frames``
for one camera. The seed of each unit comes from its identity (the seed of the record, and the
camera), not from a shared generator. Thus the images are the same, bit for bit, as the images
of one process, for each number of workers and in each order in which the workers finish. The
files of a complete session are the same; after an error the files on the disk can be different
(``flopshot.synth.session.write_session``).

``RenderPool.frames`` gives the workers the tasks of one session. A run of many sessions (the
shot sets) uses ``flopshot.synth.session.SessionRenders``: the workers get the tasks of the next
sessions while the main process writes a session.

Rules:

- ``workers`` 1 (the default of the Python functions) does not make a pool: the old path in one
  process.
- The pool uses the start method ``spawn`` on each platform (the only method on Windows): the
  tasks and their objects must be picklable, and a worker imports the modules again.
- A worker does not make a pool (no nested pools): ``RenderPool`` refuses in a worker.
- A worker ignores Ctrl+C: the main process gets it, cancels the tasks that did not start and
  stops the workers. After an exception the main process also stops the workers.
- A ``KeyboardInterrupt`` does not start in the code of ``concurrent.futures``: there it can
  leave a lock closed or a worker that the pool does not know, and the process then never ends
  (issue #400). ``RenderPool`` and ``RenderFuture`` hold Ctrl+C back during such a call
  (``_HoldCtrlC``) and raise it at the end of the call.
- After ``RenderPool.close`` the workers and the thread of the pool are at their end, also after
  a stop. The limit: a Ctrl+C in the short time before ``close`` starts to hold Ctrl+C back
  leaves the pool not stopped. The ``KeyboardInterrupt`` goes out, and the process ends only
  when the tasks are done.
- Each worker uses one BLAS thread (``flopshot.blasthreads``, issue #374): without the limit
  each worker starts one thread for each processor core, and the workers compete.
  ``write_session`` uses the same limit in the main process, thus the calculation of the images
  has one thread on each path.
- Each worker keeps a ``Renderer`` for each rig (the rays of the pixels; at most
  ``RENDERER_CACHE`` rigs), as the main process does for a session.
"""

from __future__ import annotations

import hashlib
import multiprocessing
import os
import pickle
import platform
import signal
import time
from collections import deque
from collections.abc import Iterable, Iterator
from concurrent.futures import Future, ProcessPoolExecutor, wait
from contextlib import suppress
from dataclasses import dataclass
from multiprocessing.connection import wait as wait_for_end
from multiprocessing.process import BaseProcess
from threading import Thread, current_thread, main_thread
from types import FrameType, TracebackType
from typing import Any

import numpy as np

from flopshot.blasthreads import limit_blas_threads
from flopshot.synth.camera import CAMERAS, Cam, StereoRig
from flopshot.synth.flash import Flash
from flopshot.synth.render import Renderer, RenderSettings, camera_rng, expose
from flopshot.synth.scene import Scene

#: The default number of workers of the commands is the number of processor cores less one
#: (one core stays for the main process and the computer), at most this number. One worker
#: that renders a full-size record with all the objects uses approximately 0.55 GiB of memory
#: (peak working set; peak commit approximately 0.77 GiB).
DEFAULT_WORKERS_MAX = 4
#: The largest number of workers. On Windows a process pool can have 61 workers at most; more
#: workers than processor cores do not make the renders faster.
WORKERS_LIMIT = 32
#: The number of rigs for which a worker keeps a ``Renderer``.
RENDERER_CACHE = 4
#: The main process waits for a worker in steps of this time, s, and looks for Ctrl+C after
#: each step.
_WAIT_S = 0.1
#: The largest time, s, for each step of a stop: the end of the workers, the end of the thread.
_STOP_S = 10.0

#: The result of a task: the 8-bit frame, and the electrons if the task asks for them.
type _Images = tuple[np.ndarray, np.ndarray | None]

_IN_WORKER = False
_RENDERERS: dict[str, Renderer] = {}


def default_workers() -> int:
    """The default number of workers of the commands: the processor cores that this process
    can use, less one, 1 to ``DEFAULT_WORKERS_MAX``."""
    count = os.process_cpu_count() or 1
    return max(1, min(DEFAULT_WORKERS_MAX, count - 1))


def check_workers(workers: object) -> int:
    """``workers`` if it is a whole number from 1 to ``WORKERS_LIMIT``, else ``ValueError``.
    The functions examine the value before they make a session."""
    if isinstance(workers, bool) or not isinstance(workers, int) or workers < 1:
        raise ValueError("the number of workers must be a whole number, 1 or more")
    if workers > WORKERS_LIMIT:
        raise ValueError(f"the number of workers must be {WORKERS_LIMIT} or less")
    return workers


def in_worker() -> bool:
    """True in a worker process of a ``RenderPool``."""
    return _IN_WORKER


def _init_worker() -> None:
    global _IN_WORKER
    _IN_WORKER = True
    # The main process gets Ctrl+C and stops the workers.
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    limit_blas_threads()


def rig_key(rig: StereoRig, settings: RenderSettings) -> str:
    """The key of the renderer of a rig and its settings in a worker (from the pickled bytes)."""
    return hashlib.sha256(pickle.dumps((rig, settings), protocol=5)).hexdigest()


@dataclass(frozen=True, slots=True, eq=False)
class CameraTask:
    """One camera of one frame: the scene, the flashes of the frame and the noise seed (None:
    no noise). ``key``: ``rig_key(rig, settings)``. ``electrons``: also give the signal without
    noise."""

    key: str
    rig: StereoRig
    settings: RenderSettings
    scene: Scene
    cam: Cam
    flashes: tuple[Flash, ...]
    seed: int | None
    electrons: bool = False


def _renderer(key: str, rig: StereoRig, settings: RenderSettings) -> Renderer:
    r = _RENDERERS.get(key)
    if r is None:
        if len(_RENDERERS) >= RENDERER_CACHE:
            _RENDERERS.pop(next(iter(_RENDERERS)))
        r = Renderer(rig, settings)
        _RENDERERS[key] = r
    return r


def render_camera(task: CameraTask) -> tuple[np.ndarray, np.ndarray | None]:
    """The 8-bit frame of one camera (and the electrons if ``task.electrons``): the work of
    ``render_frames`` for one camera."""
    r = _renderer(task.key, task.rig, task.settings)
    e = r.render_electrons(task.scene, task.cam, task.flashes)
    rng = None if task.seed is None else camera_rng(task.seed, task.cam)
    image = expose(e, task.rig.sensor(task.cam), rng)
    return image, (e if task.electrons else None)


def camera_tasks(
    scene: Scene,
    rig: StereoRig,
    flashes: tuple[Flash, ...],
    *,
    seed: int | None,
    settings: RenderSettings,
    key: str | None = None,
    electrons: bool = False,
) -> tuple[CameraTask, ...]:
    """The tasks of the two cameras of one frame (in the order of ``CAMERAS``)."""
    k = key or rig_key(rig, settings)
    return tuple(
        CameraTask(k, rig, settings, scene, cam, tuple(flashes), seed, electrons) for cam in CAMERAS
    )


class _HoldCtrlC:
    """In the ``with`` block, Ctrl+C sets ``pressed`` and raises nothing. The end of the block
    raises ``KeyboardInterrupt`` after Ctrl+C. Only the main thread can change the handler of a
    signal; another handler than that of Python does not change (also that of a block around
    this one). The pattern of ``flopshot.benchmark.sessionrun``."""

    def __init__(self) -> None:
        self.pressed = False
        self._active = False

    def _press(self, _signum: int, _frame: FrameType | None) -> None:
        self.pressed = True

    def __enter__(self) -> _HoldCtrlC:
        self._active = (
            current_thread() is main_thread()
            and signal.getsignal(signal.SIGINT) is signal.default_int_handler
        )
        if self._active:
            signal.signal(signal.SIGINT, self._press)
        return self

    def __exit__(self, *_exc: object) -> None:
        if self._active:
            signal.signal(signal.SIGINT, signal.default_int_handler)
        if self.pressed:
            raise KeyboardInterrupt


class RenderFuture(Future[_Images]):
    """The ``Future`` of a task of ``RenderPool.submit``. Ctrl+C in the main thread stops
    ``result``, and it does not leave a lock of the future closed. ``result`` of a cancelled
    task raises ``CancelledError``, as that of ``Future``."""

    def result(self, timeout: float | None = None) -> _Images:
        end = None if timeout is None else time.monotonic() + timeout
        with _HoldCtrlC() as ctrl_c:
            while not ctrl_c.pressed:
                left = _WAIT_S if end is None else min(_WAIT_S, end - time.monotonic())
                # ``wait`` does not see a cancelled task that the pool did not notify: ``done``
                # is examined before each step.
                if self.done() or left <= 0:
                    return super().result(timeout=0)
                wait([self], timeout=left)
        raise KeyboardInterrupt  # not reached: the end of the block raises it

    def cancel(self) -> bool:
        with _HoldCtrlC():
            return super().cancel()


def _wait_for_end(processes: list[BaseProcess]) -> bool:
    """Wait for the end of the processes, at most ``_STOP_S``. True if all are at their end.
    This does not take the exit status from the system, as ``join`` does: only one thread gets
    it, and the thread of the pool possibly waits for it at the same time."""
    end = time.monotonic() + _STOP_S
    running = {p.sentinel for p in processes}
    while running and (left := end - time.monotonic()) > 0:
        with suppress(InterruptedError):  # Windows: Ctrl+C ends the wait of the main thread
            running.difference_update(wait_for_end(list(running), timeout=left))
    return not running


def _private(owner: object, name: str) -> Any:
    """The private attribute ``name`` of an object of ``concurrent.futures`` or
    ``multiprocessing``. Another version of Python possibly does not have it: a clear error."""
    try:
        return getattr(owner, name)
    except AttributeError as exc:
        raise RuntimeError(
            f"RenderPool cannot stop its workers: Python {platform.python_version()} has no "
            f"attribute {name} in {type(owner).__name__}"
        ) from exc


def _stop_workers(processes: list[BaseProcess], manager: Thread, writer: Any) -> None:
    """Stop the workers now, and wait until they and the thread ``manager`` of the pool are at
    their end, with the limits of ``RenderPool.close``. ``writer``: the write end of the pipe
    from the workers to that thread."""
    for p in processes:
        p.terminate()
    if not _wait_for_end(processes):
        for p in processes:
            p.kill()
        _wait_for_end(processes)
    # A worker that was stopped while it sent a result leaves a part of the result in the pipe.
    # The thread waits for the other part until each write end is closed, also that of this
    # process.
    writer.close()
    # First the thread, which joins the processes. If this thread joins them at the same time,
    # one of the two gets no exit status, and Python then lists the process as active.
    manager.join(timeout=_STOP_S)
    for p in processes:
        p.join(timeout=_STOP_S)


class RenderPool:
    """Worker processes for renders. Use it as a context manager::

        with RenderPool(4) as pool:
            for images in pool.frames(tasks):
                ...

    The processes start at the first task. At the end of the ``with`` block the pool waits for
    the workers; after an exception (also Ctrl+C) it cancels the tasks and stops the workers.
    """

    def __init__(self, workers: int) -> None:
        check_workers(workers)
        if _IN_WORKER:
            raise RuntimeError("a render worker must not start a pool of workers")
        self.workers = workers
        self._executor: ProcessPoolExecutor | None = None

    def _pool(self) -> ProcessPoolExecutor:
        if self._executor is None:
            self._executor = ProcessPoolExecutor(
                max_workers=self.workers,
                mp_context=multiprocessing.get_context("spawn"),
                initializer=_init_worker,
            )
        return self._executor

    def submit(self, task: CameraTask) -> Future[_Images]:
        with _HoldCtrlC():
            future = self._pool().submit(render_camera, task)
            # ``ProcessPoolExecutor`` makes the object: it has no option for another class.
            future.__class__ = RenderFuture
            return future

    def frames(
        self, frames: Iterable[tuple[CameraTask, ...]], *, ahead: int | None = None
    ) -> Iterator[tuple[tuple[np.ndarray, np.ndarray | None], ...]]:
        """The results of each frame (a tuple of tasks), in the order of ``frames``. At most
        ``ahead`` frames (None: the number of workers plus 1) are given to the workers before
        their results are used: the memory stays small for a long session. When the caller
        stops early (an exception), the tasks that did not start are cancelled."""
        limit = self.workers + 1 if ahead is None else max(1, int(ahead))
        pending: deque[list[Future[_Images]]] = deque()
        try:
            for tasks in frames:
                pending.append([self.submit(t) for t in tasks])
                if len(pending) > limit:
                    yield tuple(f.result() for f in pending.popleft())
            while pending:
                yield tuple(f.result() for f in pending.popleft())
        finally:
            for futures in pending:
                for f in futures:
                    f.cancel()

    def close(self, *, abort: bool = False) -> None:
        """Stop the workers and wait for their end. ``abort``: do not wait for the tasks (cancel
        them and stop the processes now). Ctrl+C during the wait for the tasks does the same.

        A stop normally needs less than 1 s. Its limits (``_STOP_S``): 10 s for the end of the
        workers after ``terminate``, then ``kill`` and 10 s more, then 10 s for the thread of
        the pool and 10 s for each worker. A Ctrl+C during a stop does not make it shorter:
        ``close`` raises the ``KeyboardInterrupt`` at its end. If the thread or a worker does
        not end at the limits, ``close`` gives no message and a second ``close`` does nothing;
        Python then waits for the thread and the worker at the end of the main process.

        ``result`` of a task that was not complete at the stop raises ``CancelledError`` or
        ``BrokenProcessPool``."""
        with _HoldCtrlC() as ctrl_c:
            ex = self._executor
            if ex is None:
                return
            # ``shutdown`` does not stop a task that runs (Python 3.14 has
            # ``terminate_workers``), and it removes these references. All are read before the
            # pool changes: after an error here, a second ``close`` can stop the workers.
            processes = list(_private(ex, "_processes").values())
            manager = _private(ex, "_executor_manager_thread")
            writer = _private(_private(ex, "_result_queue"), "_writer")
            self._executor = None
            ex.shutdown(wait=False, cancel_futures=abort)
            if manager is None:  # the pool got no task
                return
            while not abort and manager.is_alive():
                manager.join(timeout=_WAIT_S)
                abort = ctrl_c.pressed
            if abort:
                _stop_workers(processes, manager, writer)

    def __enter__(self) -> RenderPool:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close(abort=exc_type is not None)


__all__ = [
    "DEFAULT_WORKERS_MAX",
    "WORKERS_LIMIT",
    "CameraTask",
    "RenderFuture",
    "RenderPool",
    "camera_tasks",
    "check_workers",
    "default_workers",
    "in_worker",
    "render_camera",
    "rig_key",
]
