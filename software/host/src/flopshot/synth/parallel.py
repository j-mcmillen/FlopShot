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
import signal
from collections import deque
from collections.abc import Iterable, Iterator
from concurrent.futures import Future, ProcessPoolExecutor
from dataclasses import dataclass
from types import TracebackType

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

    def submit(self, task: CameraTask) -> Future[tuple[np.ndarray, np.ndarray | None]]:
        return self._pool().submit(render_camera, task)

    def frames(
        self, frames: Iterable[tuple[CameraTask, ...]], *, ahead: int | None = None
    ) -> Iterator[tuple[tuple[np.ndarray, np.ndarray | None], ...]]:
        """The results of each frame (a tuple of tasks), in the order of ``frames``. At most
        ``ahead`` frames (None: the number of workers plus 1) are given to the workers before
        their results are used: the memory stays small for a long session. When the caller
        stops early (an exception), the tasks that did not start are cancelled."""
        limit = self.workers + 1 if ahead is None else max(1, int(ahead))
        pending: deque[list[Future[tuple[np.ndarray, np.ndarray | None]]]] = deque()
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
        """Stop the workers. ``abort``: do not wait for the tasks (cancel them and stop the
        processes now)."""
        ex, self._executor = self._executor, None
        if ex is None:
            return
        if not abort:
            ex.shutdown(wait=True)
            return
        # ``shutdown`` does not stop a task that runs; Python 3.14 has ``terminate_workers``.
        processes = list((getattr(ex, "_processes", None) or {}).values())
        ex.shutdown(wait=False, cancel_futures=True)
        for p in processes:
            if p.is_alive():
                p.terminate()
        for p in processes:
            p.join(timeout=10)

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
    "RenderPool",
    "camera_tasks",
    "check_workers",
    "default_workers",
    "in_worker",
    "render_camera",
    "rig_key",
]
