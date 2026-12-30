"""One BLAS thread and one OpenCV thread for each process of the test run (issue #582).

``conftest.py`` imports this module first, in the process of ``pytest`` and in each worker of
``pytest-xdist``. OpenBLAS reads ``OPENBLAS_NUM_THREADS`` when NumPy (or OpenCV) loads it, thus the
variable is set only during that import: a process that a test starts does not get it, and has the
threads that it also has without a test. A value that the user set stays.

A test of the limit itself needs a library with more threads: ``more_blas_threads``."""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager

VARIABLE = "OPENBLAS_NUM_THREADS"


def _load_with_one_thread() -> None:
    ours = VARIABLE not in os.environ
    if ours:
        os.environ[VARIABLE] = "1"
    try:
        import cv2
        import numpy  # noqa: F401
    finally:
        if ours:
            del os.environ[VARIABLE]
    cv2.setNumThreads(1)


_load_with_one_thread()


def blas_threads() -> list[int]:
    """The limit of each BLAS library of this process."""
    from threadpoolctl import threadpool_info

    return [p["num_threads"] for p in threadpool_info() if p["user_api"] == "blas"]


@contextmanager
def more_blas_threads(count: int = 3) -> Iterator[list[int]]:
    """In the ``with`` block, each BLAS library of this process has ``count`` threads, also on a
    computer with one core. Gives ``blas_threads()`` of the block.

    This sets the value of the library and then gives the control back: threadpoolctl lets only
    one thread at a time change the limit (``flopshot.blasthreads``)."""
    from threadpoolctl import ThreadpoolController

    libraries = [c for c in ThreadpoolController().lib_controllers if c.user_api == "blas"]

    def change(counts: list[int]) -> None:
        for c, n in zip(libraries, counts, strict=True):
            c.set_num_threads(n)
            if hasattr(c, "clear_controlling_thread"):  # OpenBLAS
                c.clear_controlling_thread()

    before = [c.get_num_threads() for c in libraries]
    change([count] * len(libraries))
    try:
        yield blas_threads()
    finally:
        change(before)
