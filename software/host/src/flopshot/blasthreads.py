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
  ends. Use it at the start of a worker process (the render workers), after the import of
  numpy.

The limit of OpenBLAS is one value for the full process: while a block runs, each thread of the
process has the limit. ``one_blas_thread()`` can be used in more than one thread at the same
time, and a block can be in a block. The rules for blocks of more than one thread:

- ``threadpoolctl`` lets only one thread at a time change the limit (its "controlling
  thread"). A thread gives the control back at the end of its ``threadpool_limits`` context.
  Thus each outer block enters such a context and leaves one, also when it changed nothing.
- Each block that ends sets the limit of before the first block of all the threads. A block
  never sets the limit that it found at its own start: that can be the limit of another block,
  and it would stay after the last block.
- Thus, when the blocks of two threads overlap, the block that still runs can lose the limit
  until its end. That changes only the speed.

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
    """In the ``with`` block, the BLAS library of this process uses one thread."""
    depth = getattr(_LOCAL, "depth", 0)
    if depth or _STATE.for_process:
        # A block in a block, or a process with the limit until its end: nothing to set.
        _LOCAL.depth = depth + 1
        try:
            yield
        finally:
            _LOCAL.depth = depth
        return
    with _LOCK:
        limit = threadpool_limits(limits=1, user_api="blas")
        # The start of the context of threadpoolctl: this thread counts as an owner.
        limit.__enter__()
        if _STATE.threads_in == 0:
            _STATE.first = limit
        _STATE.threads_in += 1
        first = _STATE.first
    _LOCAL.depth = 1
    try:
        yield
    finally:
        _LOCAL.depth = 0
        with _LOCK:
            _STATE.threads_in -= 1
            if _STATE.threads_in == 0:
                _STATE.first = None
            if first is not None and not _STATE.for_process:
                # The limit of before the first block, and the end of the context of
                # threadpoolctl for this thread (it gives the control back).
                first.__exit__(None, None, None)


def limit_blas_threads() -> None:
    """The BLAS library of this process uses one thread until the process ends. Call it after
    the import of numpy (a library that is loaded later does not get the limit; a second call
    sets the limit again)."""
    with _LOCK:
        _STATE.for_process = True
        threadpool_limits(limits=1, user_api="blas")
