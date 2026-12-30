"""The setup of a worker process that calculates (issue #582).

A process that calculates starts one thread for each processor core for BLAS and one for each
core for OpenCV, and the detector starts one thread for each frame. When some of these processes
run at the same time, the threads only compete: the same work needs more processor time. In a pool
of workers, the processes are the threads.

- ``prepare_worker()``: called one time at the start of a worker process. One BLAS thread, one
  OpenCV thread, Ctrl+C ignored (the main process gets it and stops the workers) and a low
  priority: the workers mostly use the processor time that the other programs do not need. The
  system gives a worker much less time while other programs calculate on all the processors: a time
  that is measured in a worker is then several times longer.
- ``SequentialDetector``: ``ClassicDetector`` for a worker. The analysis examines the frames of a
  shot one after the other. The results are the same.
- ``end_with_parent()``: the worker ends when its main process ends, also when that was killed.
- ``HoldCtrlC``: for the main process of a pool.

The users: ``flopshot.benchmark.sessionrun`` and ``flopshot.evaluate``. The workers of the live
analysis (``flopshot.core.liveworker``) and of the renders (``flopshot.synth.parallel``) have
their own setup: they keep the usual priority.

This module imports only the standard library: a new process can ignore Ctrl+C before it loads
NumPy and OpenCV.
"""

from __future__ import annotations

import logging
import multiprocessing
import os
import signal
import sys
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from multiprocessing.connection import wait
from types import FrameType
from typing import Any

log = logging.getLogger(__name__)

#: ``BELOW_NORMAL_PRIORITY_CLASS`` of the Windows API: one class below the usual one. Windows gives
#: a processor to the thread with the highest priority. Thus, when programs with the usual priority
#: calculate on all the processors, also this class gets only little time. ``IDLE_PRIORITY_CLASS``
#: also comes after each other program with a low priority.
BELOW_NORMAL_PRIORITY_CLASS = 0x4000
#: The value that ``os.nice`` adds on Linux and macOS: a smaller part of a processor that other
#: programs use too, and all of a free processor.
NICE = 10


def prepare_worker(*, low_priority: bool = True) -> None:
    """Make this process a worker: call it one time, at its start. ``low_priority``: below that of
    the other programs (see the constants above). A priority that cannot be set is only a log
    line."""
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    if low_priority:
        try:
            _set_low_priority()
        except Exception as exc:
            log.warning("the low priority of a worker process cannot be set: %s", exc)
    # The limit of BLAS applies to the libraries that are loaded: OpenCV loads NumPy.
    import cv2

    from flopshot.blasthreads import limit_blas_threads

    cv2.setNumThreads(1)
    limit_blas_threads()


def _set_low_priority() -> None:
    if sys.platform == "win32":
        import ctypes  # here: WinDLL exists only on Windows

        _set_windows_priority(ctypes.WinDLL("kernel32", use_last_error=True))
    else:
        os.nice(NICE)


def _set_windows_priority(kernel32: Any) -> None:
    import ctypes

    # A handle has 64 bits: without these types, ctypes gives and takes 32 bits.
    current = kernel32.GetCurrentProcess
    current.argtypes = []
    current.restype = ctypes.c_void_p
    set_class = kernel32.SetPriorityClass
    set_class.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    set_class.restype = ctypes.c_int
    if not set_class(current(), BELOW_NORMAL_PRIORITY_CLASS):
        code = ctypes.get_last_error()  # type: ignore[attr-defined]
        raise OSError(f"SetPriorityClass gave the error {code}")


class SequentialDetector:
    """``ClassicDetector`` without threads. ``detect_frames`` of ``flopshot.analysis.pipeline``
    makes threads only for the exact type ``ClassicDetector``."""

    def __init__(self) -> None:
        from flopshot.analysis.detect import ClassicDetector

        self._detector = ClassicDetector()
        self.name = self._detector.name
        self.version = self._detector.version

    def detect(self, image: Any, context: Any) -> Any:
        return self._detector.detect(image, context)


def end_with_parent() -> None:
    """In a process of ``multiprocessing``: a thread waits for the end of the parent process, and
    then ends this process at once, also in a calculation."""
    parent = multiprocessing.parent_process()
    assert parent is not None, "not a process of multiprocessing"

    def watch() -> None:
        wait([parent.sentinel])
        os._exit(1)

    threading.Thread(target=watch, name="parent-watch", daemon=True).start()


@contextmanager
def start_without_ctrl_c() -> Iterator[None]:
    """A process that starts in the block does not get Ctrl+C before ``prepare_worker`` (Linux,
    macOS): a new process has the blocked signals of the thread that starts it. Windows has no such
    setting: there, a Ctrl+C during the start of a worker can print a traceback. The pattern of
    ``flopshot.core.liveworker``."""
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


class HoldCtrlC:
    """In the ``with`` block, Ctrl+C sets ``pressed`` and raises nothing. ``check`` raises
    ``KeyboardInterrupt`` after Ctrl+C. Only the main thread can change the handler of a signal;
    another handler than that of Python does not change."""

    def __init__(self) -> None:
        self.pressed = False
        self._active = False

    def _press(self, _signum: int, _frame: FrameType | None) -> None:
        self.pressed = True

    def check(self) -> None:
        if self.pressed:
            raise KeyboardInterrupt

    def __enter__(self) -> HoldCtrlC:
        self._active = (
            threading.current_thread() is threading.main_thread()
            and signal.getsignal(signal.SIGINT) is signal.default_int_handler
        )
        if self._active:
            signal.signal(signal.SIGINT, self._press)
        return self

    def __exit__(self, *_exc: object) -> None:
        if self._active:
            signal.signal(signal.SIGINT, signal.default_int_handler)


__all__ = [
    "HoldCtrlC",
    "SequentialDetector",
    "end_with_parent",
    "prepare_worker",
    "start_without_ctrl_c",
]
