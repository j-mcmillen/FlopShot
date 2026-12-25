"""Writer and reader of ``link.log`` (shot record format, section 6.3).

Each line of the file: UTC time, a tab, ``<`` (received) or ``>`` (sent), a tab, the line.

The writer has its own thread. The link reader thread only puts the line in a queue, so it
never waits for the disk. The writer thread writes each line and flushes the file
immediately, so the file is complete up to the last line if the app stops.

If the last line of an existing file has no line end (for example after a loss of power), the
writer first adds a line end. Thus the next line is not joined to the damaged line.
"""

from __future__ import annotations

import queue
import threading
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import TextIO

from flopshot.link.clock import AppClock, parse_utc

RECEIVED = "<"
SENT = ">"


@dataclass(frozen=True, slots=True)
class LogLine:
    utc: str
    direction: str
    line: str

    @property
    def utc_us(self) -> int:
        return parse_utc(self.utc)


class LinkLog:
    """Appends lines to a ``link.log`` file. Thread-safe; ``write`` never blocks."""

    def __init__(self, path: Path, clock: AppClock) -> None:
        self.path = Path(path)
        self._clock = clock
        self._queue: queue.SimpleQueue[tuple[int, str, str] | None] = queue.SimpleQueue()
        torn = _ends_without_newline(self.path)
        self._file: TextIO = self.path.open("a", encoding="utf-8", newline="\n")
        if torn:
            self._file.write("\n")
            self._file.flush()
        self._thread = threading.Thread(target=self._run, name="link-log", daemon=True)
        self._closed = False
        self.error: OSError | None = None
        self._thread.start()

    def write(self, app_ns: int, direction: str, line: str) -> None:
        """Queue one line. ``app_ns`` is the app time when the line was sent or received."""
        if direction not in (RECEIVED, SENT):
            raise ValueError(f"bad direction {direction!r}")
        if not self._closed:
            self._queue.put((app_ns, direction, line))

    def close(self) -> None:
        """Write the queued lines, then close the file."""
        if self._closed:
            return
        self._closed = True
        self._queue.put(None)
        self._thread.join()

    def _run(self) -> None:
        try:
            while True:
                item = self._queue.get()
                if item is None:
                    break
                app_ns, direction, line = item
                if self.error is None:
                    try:
                        self._file.write(f"{self._clock.utc_text(app_ns)}\t{direction}\t{line}\n")
                        self._file.flush()
                    except OSError as exc:  # disk full and similar: keep the link running
                        self.error = exc
        finally:
            self._file.close()

    def __enter__(self) -> LinkLog:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


def _ends_without_newline(path: Path) -> bool:
    """True if the file exists, is not empty and its last byte is not a line end. (The same as
    in ``storage/events.py``: the storage package imports this module.)"""
    try:
        with path.open("rb") as f:
            if f.seek(0, 2) == 0:
                return False
            f.seek(-1, 2)
            return f.read(1) != b"\n"
    except FileNotFoundError:
        return False


def read_link_log(path: Path) -> Iterator[LogLine]:
    """The lines of a ``link.log`` file. Lines that do not have the format are skipped."""
    with Path(path).open(encoding="utf-8", newline="\n") as f:
        for raw in f:
            raw = raw.rstrip("\n").rstrip("\r")
            parts = raw.split("\t", 2)
            if len(parts) != 3 or parts[1] not in (RECEIVED, SENT):
                continue
            try:
                parse_utc(parts[0])
            except ValueError:
                continue
            yield LogLine(parts[0], parts[1], parts[2])
