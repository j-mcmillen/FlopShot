"""The limit of the threads of the numeric library (BLAS).

numpy gives its matrix operations to a BLAS library (OpenBLAS on the usual installs). That
library starts one thread for each processor core. For the small matrices of FlopShot the
threads give no gain, and they compete for the processor when more than one process or thread
calculates at the same time (issue #374; item 14 of issue #346).

Two functions:

- ``one_blas_thread()``: a context manager. In the ``with`` block, the BLAS library of this
  process uses one thread. After the block, the limit is the limit of before. Use it around a
  calculation in a process that also does other work (the camera calibration).
- ``limit_blas_threads()``: the BLAS library of this process uses one thread until the process
  ends. Use it at the start of a worker process (the render workers).

``one_blas_thread()`` can be used in more than one thread at the same time, and a block can be
in a block. Some builds of the library keep the limit for each thread (OpenBLAS 0.3.34, for a
thread that is not the main thread), and other builds keep one limit for the full process.
Thus the outer block of each thread sets the limit in its own thread. When it ends, it sets,
in its own thread, the limit of before the first block of all the threads. With a library that
has one limit for the process, a block of another thread that still runs then loses the limit
until its end: that changes only the speed. The limit cannot stay at one thread after the last
block. ``threadpoolctl.threadpool_info()`` does not always show a limit of a thread that is
not the main thread.

The limit changes only the number of threads. A matrix product of one thread and a matrix
product of more threads can be different in the last bits, thus code whose output is compared
bit for bit must use the same limit on each path.
"""

from __future__ import annotations

import threading
from collections.abc import Iterator
from contextlib import contextmanager

from threadpoolctl import threadpool_limits

__all__ = ["limit_blas_threads", "one_blas_thread"]

_LOCK = threading.Lock()


class _State:
    """The state of the module, in one object. The module has no number or flag as a module
    value: the render cache of the tests compares the module values of each module that a
    render imports, and a value that changes in a block would look like changed code."""

    def __init__(self) -> None:
        #: The number of threads that are in a ``one_blas_thread`` block now.
        self.threads_in = 0
        #: The limit object of the first of these threads. It knows the limit of before all
        #: the blocks.
        self.first: threadpool_limits | None = None
        #: True after ``limit_blas_threads``: the limit stays until the process ends.
        self.for_process = False


_STATE = _State()
#: ``depth``: the number of blocks of this thread that run now.
_LOCAL = threading.local()


@contextmanager
def one_blas_thread() -> Iterator[None]:
    """In the ``with`` block, the BLAS library uses one thread for the work of this thread."""
    depth = getattr(_LOCAL, "depth", 0)
    _LOCAL.depth = depth + 1
    first = None
    if depth == 0:
        with _LOCK:
            limit = threadpool_limits(limits=1, user_api="blas")
            if _STATE.threads_in == 0:
                _STATE.first = limit
            _STATE.threads_in += 1
            first = _STATE.first
    try:
        yield
    finally:
        _LOCAL.depth = depth
        if depth == 0:
            with _LOCK:
                _STATE.threads_in -= 1
                if _STATE.threads_in == 0:
                    _STATE.first = None
                if not _STATE.for_process and first is not None:
                    first.restore_original_limits()


def limit_blas_threads() -> None:
    """The BLAS library of this process uses one thread until the process ends. Call it in the
    thread that calculates (a library with a limit for each thread limits only that thread)."""
    with _LOCK:
        if not _STATE.for_process:
            _STATE.for_process = True
            threadpool_limits(limits=1, user_api="blas")
