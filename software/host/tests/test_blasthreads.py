"""Tests of ``flopshot.blasthreads``: the limit of the BLAS threads (issue #374)."""

from __future__ import annotations

import subprocess
import sys
import threading

import pytest
from threadpoolctl import threadpool_info

from flopshot.blasthreads import one_blas_thread


def _blas_threads() -> list[int]:
    return [p["num_threads"] for p in threadpool_info() if p["user_api"] == "blas"]


@pytest.fixture
def before() -> list[int]:
    import numpy  # noqa: F401  (loads the BLAS library)

    threads = _blas_threads()
    if not threads or max(threads) < 2:
        pytest.skip("no BLAS library with more than one thread")
    return threads


def test_the_limit_is_one_in_the_block_and_goes_back(before: list[int]) -> None:
    with one_blas_thread():
        assert set(_blas_threads()) == {1}
        with one_blas_thread():
            assert set(_blas_threads()) == {1}
        assert set(_blas_threads()) == {1}
    assert _blas_threads() == before


def test_the_limit_goes_back_after_an_error(before: list[int]) -> None:
    with pytest.raises(ValueError), one_blas_thread():
        raise ValueError("test")
    assert _blas_threads() == before


def test_blocks_of_two_threads_that_overlap_give_the_limit_back(before: list[int]) -> None:
    """The main thread starts its block first and ends it first; a second thread ends its
    block last. After the two blocks, the limit is the limit of before. (The test reads the
    limit only in the main thread: see the module text.)"""
    b_in, a_end, b_end = (threading.Event() for _ in range(3))

    def b() -> None:
        with one_blas_thread():
            b_in.set()
            a_end.wait(10)
        b_end.set()

    with one_blas_thread():
        assert set(_blas_threads()) == {1}
        thread = threading.Thread(target=b)
        thread.start()
        assert b_in.wait(10)
    a_end.set()
    thread.join(10)
    assert b_end.is_set()
    assert _blas_threads() == before
    with one_blas_thread():
        assert set(_blas_threads()) == {1}
    assert _blas_threads() == before


def test_the_limit_of_the_process_stays() -> None:
    """``limit_blas_threads`` in a new process: the limit stays, also after a block."""
    code = (
        "import numpy\n"
        "from threadpoolctl import threadpool_info\n"
        "from flopshot.blasthreads import limit_blas_threads, one_blas_thread\n"
        "n = lambda: [p['num_threads'] for p in threadpool_info() if p['user_api'] == 'blas']\n"
        "limit_blas_threads()\n"
        "first = n()\n"
        "with one_blas_thread():\n"
        "    pass\n"
        "limit_blas_threads()\n"
        "print(first, n())\n"
    )
    out = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True, timeout=120
    ).stdout.split("] [")
    first = out[0].strip("[] \n")
    last = out[1].strip("[] \n")
    if not first:
        pytest.skip("no BLAS library with a thread pool")
    assert set(first.split(", ")) == {"1"}
    assert last == first
