"""Functions for ``test_core_live_workers.py`` that run in the worker processes of the live
analysis. They are in a small module of their own: a new process imports it by its name."""

from __future__ import annotations

import logging
import os
import socket
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import numpy as np

from flopshot.core import liveworker

Calculate = Callable[[], Any]


def tell_the_process(calculate: Calculate) -> tuple[Any, dict[str, Any]]:
    """The calculation, and what the main worker is."""
    import cv2
    from threadpoolctl import threadpool_info

    from flopshot.analysis import orientation, pattern

    result = calculate()
    logging.getLogger("flopshot.analysis.of_the_test").warning("a line of the worker")
    qt = [m for m in sys.modules if m.split(".")[0] in ("PySide6", "shiboken6", "pyqtgraph")]
    return result, {
        "pid": os.getpid(),
        "qt": qt,
        "blas": [p["num_threads"] for p in threadpool_info() if p["user_api"] == "blas"],
        "opencv": cv2.getNumThreads(),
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


def fail_in_a_frame(calculate: Calculate) -> tuple[Any, Any]:
    from flopshot.analysis.detect import classic

    def detect(self: Any, image: Any, context: Any) -> Any:
        raise ValueError(f"frame of camera {context.camera}")

    classic.ClassicDetector.detect = detect  # type: ignore[method-assign]
    return calculate(), None


# ---------------------------------------------------------------- the functions of a process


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
