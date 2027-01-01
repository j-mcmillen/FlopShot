"""Functions for ``test_core_live_workers.py`` that run in the worker processes of the live
analysis. They are in a small module of their own: a new process imports it by its name."""

from __future__ import annotations

import logging
import os
import signal
import socket
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from flopshot.core import liveworker

Calculate = Callable[[], Any]


def tell_the_process(calculate: Calculate) -> tuple[Any, dict[str, Any]]:
    """The calculation, and what the main worker is."""
    import cv2
    from threadpoolctl import threadpool_info

    from flopshot.analysis import orientation, pattern

    fields, grid = pattern.mark_field.cache_info(), orientation.so3_grid.cache_info()
    result = calculate()
    logging.getLogger("flopshot.analysis.of_the_test").warning("a line of the worker")
    qt = [m for m in sys.modules if m.split(".")[0] in ("PySide6", "shiboken6", "pyqtgraph")]
    return result, {
        "pid": os.getpid(),
        "qt": qt,
        "blas": [p["num_threads"] for p in threadpool_info() if p["user_api"] == "blas"],
        "opencv": cv2.getNumThreads(),
        "ignores_ctrl_c": signal.getsignal(signal.SIGINT) == signal.SIG_IGN,
        "fields_before": fields.currsize,
        "grid_before": grid.currsize,
        "fields": pattern.mark_field.cache_info().currsize,
        "grid": orientation.so3_grid.cache_info().currsize,
        "warm_threads": sum(t.name == "spin-warm-up" for t in threading.enumerate()),
    }


def crash(calculate: Calculate) -> tuple[Any, Any]:
    os._exit(3)


def hang(calculate: Calculate) -> tuple[Any, Any]:
    time.sleep(600.0)
    return None, None


def fail(calculate: Calculate) -> tuple[Any, Any]:
    raise ValueError("a value of the test")


def _fail_in_each_frame() -> None:
    from flopshot.analysis.detect import classic

    def detect(self: Any, image: Any, context: Any) -> Any:
        raise ValueError(f"frame of camera {context.camera}")

    classic.ClassicDetector.detect = detect  # type: ignore[method-assign]


def fail_in_a_frame(calculate: Calculate) -> tuple[Any, Any]:
    _fail_in_each_frame()
    return calculate(), None


def fail_in_a_frame_of_the_main_worker(calculate: Calculate) -> tuple[Any, Any]:
    """Only the detector of the main worker fails, and only for this shot. With
    ``helper_that_waits_for_the_main_worker``, the main worker always gets a frame."""
    from flopshot.analysis.detect import classic

    def detect(self: Any, image: Any, context: Any) -> Any:
        Path(os.environ["TEST_MAIN_FRAME_FILE"]).touch()
        raise ValueError("a frame of the main worker")

    real = classic.ClassicDetector.detect
    classic.ClassicDetector.detect = detect  # type: ignore[method-assign]
    try:
        return calculate(), None
    finally:
        classic.ClassicDetector.detect = real  # type: ignore[method-assign]


def _no_memory() -> None:
    raise MemoryError("no memory in the test")


class CannotBeRead:
    """Its pickle is good, but the process that reads it gets a ``MemoryError``."""

    def __reduce__(self) -> tuple[Any, ...]:
        return _no_memory, ()


class CannotBeSent:
    """As ``Run``, but the process that sends it gets a ``MemoryError``."""

    def __reduce__(self) -> tuple[Any, ...]:
        raise MemoryError("no memory in the test")

    def __call__(self, calculate: Calculate) -> tuple[Any, Any]:
        return calculate(), None


def answer_cannot_be_read(calculate: Calculate) -> tuple[Any, Any]:
    return calculate(), CannotBeRead()


# ---------------------------------------------------------------- the functions of a process


class _WrongNumber:
    """The pipe of the main worker: each request gets the number of the request before it."""

    def __init__(self, pipe: Any) -> None:
        self._pipe = pipe
        self.send = pipe.send

    def recv(self) -> tuple[Any, ...]:
        number, *rest = self._pipe.recv()
        return number - 1, *rest


def main_with_a_wrong_number(app: Any, *args: Any) -> None:
    liveworker.main_process(_WrongNumber(app), *args)  # type: ignore[arg-type]


def helper_that_tells(main: Any, level: int) -> None:
    """``helper_process`` whose detector gives what the process is, and writes a log line."""
    import cv2

    from flopshot.analysis.detect import ClassicDetector

    cv2.setNumThreads(3)  # so that the limit is seen also on a computer with one core

    def detect(self: Any, image: Any, context: Any) -> dict[str, Any]:
        from threadpoolctl import threadpool_info

        logging.getLogger("flopshot.analysis.of_the_test").warning("a line of the helper")
        return {
            "blas": [p["num_threads"] for p in threadpool_info() if p["user_api"] == "blas"],
            "opencv": cv2.getNumThreads(),
            "ignores_ctrl_c": signal.getsignal(signal.SIGINT) == signal.SIG_IGN,
        }

    ClassicDetector.detect = detect  # type: ignore[method-assign, assignment]
    liveworker.helper_process(main, level)


def helper_that_fails_in_a_frame(main: Any, level: int) -> None:
    """With ``fail_in_a_frame`` for the main worker, each frame fails in the two processes: the
    helper can detect all the frames while the main worker does the flight fit."""
    _fail_in_each_frame()
    liveworker.helper_process(main, level)


def helper_that_waits_for_the_main_worker(main: Any, level: int) -> None:
    """A correct helper. It keeps its first frame until the main worker has a frame: else it can
    detect all the frames while the main worker does the flight fit."""
    from flopshot.analysis.detect import ClassicDetector

    real = ClassicDetector.detect
    file = Path(os.environ["TEST_MAIN_FRAME_FILE"])

    def detect(self: Any, image: Any, context: Any) -> Any:
        end = time.monotonic() + 30.0
        while not file.exists() and time.monotonic() < end:
            time.sleep(0.005)
        return real(self, image, context)

    ClassicDetector.detect = detect  # type: ignore[method-assign]
    liveworker.helper_process(main, level)


def ends_at_once(*_args: object) -> None:
    os._exit(4)


def stops_with_an_error(app: Any, warm: Any, helper: Any, level: int) -> None:
    app.send(liveworker._Stopped("Traceback ...\nImportError: no such module"))
    os._exit(1)


def never_ready(*_args: object) -> None:
    time.sleep(600.0)


def helper_ends_at_the_first_frame(main: Any, level: int) -> None:
    main.recv()
    os._exit(5)


def _connect(port: str) -> None:
    """The test sees the end of this process: the system then closes the connection."""
    line = socket.create_connection(("127.0.0.1", int(port)), timeout=30)
    globals().setdefault("_LINES", []).append(line)


def main_with_a_line(*args: Any) -> None:
    _connect(os.environ["TEST_LINE_PORT"])
    liveworker.main_process(*args)


def helper_with_a_line(*args: Any) -> None:
    _connect(os.environ["TEST_LINE_PORT"])
    liveworker.helper_process(*args)


# ---------------------------------------------------------------- a detector without processes


@dataclass(frozen=True)
class Context:
    camera: str


class SimpleDetector:
    name = "simple"
    version = "1"

    def __init__(self, seconds: float = 0.0, bad: tuple[int, ...] = ()) -> None:
        self.seconds = seconds
        self.bad = bad
        self.seen: list[int] = []

    def detect(self, image: np.ndarray, context: Context) -> tuple[int, str]:
        number = int(image[0, 0])
        self.seen.append(number)
        time.sleep(self.seconds)
        if number in self.bad:
            raise ValueError(f"frame {number}")
        return number, context.camera
