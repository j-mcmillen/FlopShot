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

The limit changes only the number of threads. A matrix product of one thread and a matrix
product of more threads can be different in the last bits, thus code whose output is compared
bit for bit must use the same limit on each path.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from threadpoolctl import threadpool_limits

__all__ = ["limit_blas_threads", "one_blas_thread"]

#: The limit of ``limit_blas_threads``. The object is kept: the limit stays while it is alive.
_PROCESS_LIMIT: threadpool_limits | None = None


@contextmanager
def one_blas_thread() -> Iterator[None]:
    """In the ``with`` block, the BLAS library of this process uses one thread."""
    with threadpool_limits(limits=1, user_api="blas"):
        yield


def limit_blas_threads() -> None:
    """The BLAS library of this process uses one thread until the process ends."""
    global _PROCESS_LIMIT
    if _PROCESS_LIMIT is None:
        _PROCESS_LIMIT = threadpool_limits(limits=1, user_api="blas")
