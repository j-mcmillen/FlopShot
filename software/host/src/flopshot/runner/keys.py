"""Keys on the console for the headless runner.

On Windows with a console, ``msvcrt`` gives each key at once. Elsewhere (and when the input
is a pipe, for example in a test), a thread reads lines; each character of a line is a key,
so "m" then Enter gives the key "m".
"""

from __future__ import annotations

import queue
import sys
import threading
import time
from typing import TextIO


class KeyReader:
    """``get(timeout)`` gives the next key (lower case) or None."""

    def __init__(self, stream: TextIO | None = None) -> None:
        self._stream = stream if stream is not None else sys.stdin
        self._keys: queue.Queue[str] = queue.Queue()
        self._msvcrt = None
        if stream is None and sys.platform == "win32" and self._isatty():
            import msvcrt

            self._msvcrt = msvcrt
        else:
            threading.Thread(target=self._read_lines, name="runner-keys", daemon=True).start()

    @property
    def line_mode(self) -> bool:
        return self._msvcrt is None

    def _isatty(self) -> bool:
        try:
            return self._stream.isatty()
        except (AttributeError, ValueError):
            return False

    def _read_lines(self) -> None:
        for line in self._stream:
            for ch in line.strip():
                self._keys.put(ch.lower())
        self._keys.put("\x04")  # end of the input

    def get(self, timeout: float) -> str | None:
        if self._msvcrt is not None:
            end = time.monotonic() + timeout
            while True:
                if self._msvcrt.kbhit():
                    return self._msvcrt.getwch().lower()
                if time.monotonic() >= end:
                    return None
                time.sleep(0.02)
        try:
            return self._keys.get(timeout=timeout)
        except queue.Empty:
            return None
