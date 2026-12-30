"""Tests of ``flopshot.blasthreads``: the limit of the BLAS threads (issue #374)."""

from __future__ import annotations

import os
import queue
import subprocess
import sys
import threading
from collections.abc import Callable, Iterator

import pytest
from blas_rig import VARIABLE, more_blas_threads
from blas_rig import blas_threads as _blas_threads

from flopshot.blasthreads import one_blas_thread


@pytest.fixture
def before() -> Iterator[list[int]]:
    """The process of the tests has one BLAS thread: these tests need more."""
    with more_blas_threads() as threads:
        if not threads or max(threads) < 2:
            pytest.skip("no BLAS library with more than one thread")
        yield threads


def test_a_process_of_the_test_run_has_one_thread() -> None:
    """``blas_rig.py``, also in a worker of pytest-xdist. A child process has no limit from it."""
    import cv2

    if VARIABLE not in os.environ:
        assert set(_blas_threads()) <= {1}
    assert cv2.getNumThreads() == 1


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


def _in_thread(work: Callable[[], object]) -> object:
    out: list[object] = []
    thread = threading.Thread(target=lambda: out.append(work()))
    thread.start()
    thread.join(30)
    assert out, "the thread did not end"
    return out[0]


def _limit_in_a_block() -> list[int]:
    with one_blas_thread():
        return _blas_threads()


def test_the_limit_works_in_each_thread_one_after_the_other(before: list[int]) -> None:
    """threadpoolctl lets only one thread at a time change the limit. A block must give that
    control back, or the block of the next thread sets no limit (review of pull request
    #381). Two threads stay alive during the test: a thread that ended gives the control
    back without help."""
    stop = threading.Event()
    jobs: list[queue.Queue] = [queue.Queue(), queue.Queue()]
    results: queue.Queue = queue.Queue()

    def live(n: int) -> None:
        while not stop.is_set():
            try:
                jobs[n].get(timeout=0.05)
            except queue.Empty:
                continue
            results.put(_limit_in_a_block())

    threads = [threading.Thread(target=live, args=(n,)) for n in (0, 1)]
    for thread in threads:
        thread.start()
    try:
        seen = []
        for who in (0, "main", 1, 0, "main", 1):
            if who == "main":
                seen.append(_limit_in_a_block())
            else:
                jobs[who].put(None)
                seen.append(results.get(timeout=30))
            assert _blas_threads() == before
    finally:
        stop.set()
        for thread in threads:
            thread.join(30)
    assert [set(s) for s in seen] == [{1}] * 6


def test_blocks_of_threads_that_overlap_give_the_limit_back(before: list[int]) -> None:
    """The main thread starts its block first and ends it first; a second thread ends its
    block last. Then many threads with blocks that overlap at random. After the blocks, the
    limit is the limit of before, and a new block has the limit."""
    b_in, a_end = threading.Event(), threading.Event()

    def b() -> None:
        with one_blas_thread():
            b_in.set()
            a_end.wait(10)

    with one_blas_thread():
        assert set(_blas_threads()) == {1}
        thread = threading.Thread(target=b)
        thread.start()
        assert b_in.wait(10)
    a_end.set()
    thread.join(10)
    assert not thread.is_alive()
    assert _blas_threads() == before

    def many() -> None:
        for _ in range(40):
            with one_blas_thread(), one_blas_thread():
                pass

    threads = [threading.Thread(target=many) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    assert _blas_threads() == before
    assert set(_in_thread(_limit_in_a_block)) == {1}
    assert set(_limit_in_a_block()) == {1}
    assert _blas_threads() == before


def test_an_error_of_the_limit_does_not_stop_the_next_block(
    before: list[int], monkeypatch: pytest.MonkeyPatch
) -> None:
    import flopshot.blasthreads as module

    def fails(**_kwargs: object) -> None:
        raise OSError("test")

    with monkeypatch.context() as patch:
        patch.setattr(module, "threadpool_limits", fails)
        with pytest.raises(OSError), one_blas_thread():
            pass
    assert set(_limit_in_a_block()) == {1}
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
