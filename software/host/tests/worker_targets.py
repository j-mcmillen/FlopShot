"""Functions that the workers of ``test_evaluate.py`` and of ``test_workerprocess.py`` call. A
worker process (start method ``spawn``) imports them from this module."""

from __future__ import annotations

import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

FOLDER = "TEST_EVALUATE_FOLDER"
PORT = "TEST_EVALUATE_PORT"
BAD_STARTS = "TEST_EVALUATE_BAD_STARTS"


def the_process(*_args: Any) -> dict[str, Any]:
    """What a worker is."""
    import cv2
    from blas_rig import blas_threads

    return {
        "pid": os.getpid(),
        "blas": blas_threads(),
        "opencv": cv2.getNumThreads(),
        "ignores_ctrl_c": signal.getsignal(signal.SIGINT) == signal.SIG_IGN,
        "nice": os.nice(0) if sys.platform != "win32" else None,
        "qt": any(name.startswith("PySide6") for name in sys.modules),
    }


def process_and_detector(_inp: Any, detector: Any) -> dict[str, Any]:
    return {**the_process(), "detector": type(detector).__name__, "name": detector.name}


def record_number(inp: Any, _detector: Any) -> int:
    """The first record ends after the start of the last one: the sequence of the ends is another
    one than that of the records."""
    last = Path(os.environ[FOLDER]) / "last"
    if inp.record.number == 3:
        last.touch()
    end = time.monotonic() + 60.0
    while inp.record.number == 1 and not last.exists() and time.monotonic() < end:
        time.sleep(0.02)
    return inp.record.number


def second_fails(inp: Any, _detector: Any) -> int:
    if inp.record.number == 2:
        raise RuntimeError("the second record")
    return inp.record.number


def second_ends_the_process(inp: Any, _detector: Any) -> int:
    if inp.record.number == 2:
        os._exit(7)
    return inp.record.number


def not_plain(inp: Any, _detector: Any) -> Any:
    return (lambda: 0) if inp.record.number == 1 else {1, 2}


def number_then_wait(inp: Any, _detector: Any) -> int:
    """The first record gives its number. Each other record connects to the test and waits: the
    system closes the connection at the end of the process."""
    if inp.record.number > 1:
        line = socket.create_connection(("127.0.0.1", int(os.environ[PORT])), timeout=30)
        globals().setdefault("_LINES", []).append(line)
        time.sleep(600.0)
    return inp.record.number


def ends_at_its_start(pipe: Any, options: Any) -> None:
    """In place of ``evaluate._worker``. ``BAD_STARTS``: the numbers of the workers of the run (from
    1) that end before their first message."""
    from flopshot.evaluate import _worker

    number = 1
    while True:
        try:
            (Path(os.environ[FOLDER]) / f"start-{number}").touch(exist_ok=False)
            break
        except FileExistsError:
            number += 1
    if str(number) in os.environ[BAD_STARTS].split(","):
        os._exit(9)
    _worker(pipe, options)


def odd_values(inp: Any, _detector: Any) -> Any:
    """1: a list that contains itself. 2: a text that UTF-8 cannot show."""
    value: list[Any] = [inp.record.number]
    if inp.record.number == 1:
        value.append(value)
    return value if inp.record.number != 2 else "\udc80"


def writes_to_the_output(inp: Any, _detector: Any) -> str:
    print("from print \u6f22")
    os.write(1, b"from the descriptor\n")
    subprocess.run([sys.executable, "-c", "print('from a program')"], check=True)
    return "\u00e9 \u6f22 \udc80"


def out_is_a_folder(inp: Any, _detector: Any) -> int:
    """The file of the results cannot be written any more."""
    (Path(os.environ[FOLDER]) / "out.jsonl").mkdir(exist_ok=True)
    return inp.record.number


def out_has_no_folder(inp: Any, _detector: Any) -> int:
    folder = Path(os.environ[FOLDER]) / "new"
    folder.touch(exist_ok=True)
    return inp.record.number


def session_that_waits(work: str, name: str) -> dict[str, Any]:
    """A session function of ``run_sessions`` that connects to the test and does not end."""
    line = socket.create_connection(("127.0.0.1", int(os.environ[PORT])), timeout=30)
    globals().setdefault("_LINES", []).append(line)
    time.sleep(600.0)
    return {"key": name, "entry": None}


def session_process(work: str, name: str) -> dict[str, Any]:
    """A session function of ``run_sessions``."""
    from flopshot.benchmark.sessionrun import worker_detector

    return {
        "key": name,
        "entry": {"folder": name},
        **the_process(),
        "detector": type(worker_detector()).__name__,
    }
