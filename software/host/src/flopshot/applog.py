"""The log file of the capture app (issue #423; design document, section 12.1).

``setup`` starts the log of this process: one log file for each run in the log folder, the log
lines on the console, ``faulthandler`` with a file of its own, and the hooks for unexpected
errors (``install_error_hooks``). ``AppLog.close`` restores all that ``setup`` changed.

The names of the files of a run (UTC start time, process id):

- ``flopshot-20261224T101500Z-p1234.log``: the newest part. At 5 MB it gets the suffix ``.1``
  (then ``.2``, ``.3``), and a new part starts.
- ``flopshot-20261224T101500Z-p1234.fault.log``: the output of ``faulthandler`` (a crash of the
  process). A normal end deletes this file if it is empty.

This module does not import Qt. The Qt messages come from ``flopshot.ui.qtlog``.
"""

from __future__ import annotations

import contextlib
import faulthandler
import logging
import os
import platform
import re
import sys
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

from flopshot import secretnames

#: The files of all the runs in the log folder: the log files, their old parts, the fault files.
LOG_FILE_GLOB = "flopshot-*.log*"
#: The levels of the option ``--log-level``.
LEVELS = ("debug", "info", "warning", "error")
DEFAULT_LEVEL = "info"
#: A part of the log file has at most this size; a run keeps at most this number of old parts.
MAX_BYTES = 5_000_000
OLD_PARTS = 3
KEEP_RUNS = 20
#: After an error of a write to the file, the next try comes after this time. A folder of the
#: network that is gone can stop each try for some seconds.
RETRY_S = 30.0

FILE_FORMAT = "%(asctime)s %(levelname)s %(threadName)s %(name)s: %(message)s"
CONSOLE_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"
#: The logger of the unexpected errors.
UNEXPECTED = "flopshot.unexpected"
#: The level ``debug`` applies to these loggers only. The other packages stay at ``info``: their
#: debug lines can have complete requests (for example the images for the VLM labeller).
DEBUG_LOGGERS = ("flopshot", "qt")

_RUN_FILE = re.compile(r"flopshot-(\d{8}T\d{6}Z)-p(\d+)(\.fault)?\.log(?:\.(\d+))?")

_current: AppLog | None = None


def default_log_dir() -> Path:
    """The log folder without ``--log-dir``. It does not move with the data root."""
    return Path.home() / "FlopShot" / "logs"


def run_file_name(start: datetime, pid: int) -> str:
    """The name of the log file of a run. ``start``: the start time of the run."""
    return f"flopshot-{start.astimezone(UTC):%Y%m%dT%H%M%SZ}-p{pid}.log"


@dataclass
class AppLog:
    """The log of one run. ``path`` does not exist if the log folder cannot be written."""

    log_dir: Path
    path: Path
    fault_path: Path
    _undo: list[Callable[[], None]] = field(default_factory=list, repr=False)

    def files(self) -> list[Path]:
        """The files of this run that exist: the newest part first, the fault file last."""
        # One number more than ``OLD_PARTS``: the oldest part during a rotation.
        parts = [self.path.with_name(f"{self.path.name}.{n}") for n in range(1, OLD_PARTS + 2)]
        return [p for p in (self.path, *parts, self.fault_path) if p.is_file()]

    def close(self) -> None:
        """Restore the handlers, the levels, the hooks and ``faulthandler``. A second call does
        nothing. An error of one step (for example a full disk) gives a warning on the console,
        and the other steps continue."""
        global _current
        if _current is self:
            _current = None
        while self._undo:
            step = self._undo.pop()
            try:
                step()
            except (OSError, ValueError) as exc:  # ValueError: the file is closed already
                _warn(f"The end of the log file has an error: {exc}")


def current() -> AppLog | None:
    """The log of this process, or None before ``setup`` and after ``close``."""
    return _current


def setup(
    log_dir: Path | None = None,
    level: str = DEFAULT_LEVEL,
    *,
    console: bool = True,
    header: Mapping[str, object] | None = None,
    keep_runs: int = KEEP_RUNS,
    hooks: bool = True,
    now: datetime | None = None,
) -> AppLog:
    """Start the log of this process.

    ``header``: values for the first lines of the file (a value that is a mapping gives one line
    for each of its keys). The values of secrets are not written (``without_secrets``).
    ``log_dir``: a relative folder becomes an absolute path (``AppLog.log_dir``).
    ``keep_runs``: the number of runs that stay in the folder, with this run. ``now``: the start
    time (tests).

    A log folder that cannot be written gives a warning on the console, and the app continues
    without the file.
    """
    global _current
    if level not in LEVELS:
        raise ValueError(f"the log level must be one of {', '.join(LEVELS)}, not {level!r}")
    if _current is not None:
        _current.close()
    folder = default_log_dir() if log_dir is None else Path(log_dir)
    with contextlib.suppress(OSError):  # the current folder of the process is gone
        folder = Path(os.path.abspath(folder))
    path = folder / run_file_name(now or datetime.now(UTC), os.getpid())
    run = AppLog(folder, path, path.with_name(f"{path.stem}.fault.log"))
    _set_levels(run, getattr(logging, level.upper()))
    try:
        folder.mkdir(parents=True, exist_ok=True)
        handler = _RunFileHandler(
            path,
            maxBytes=MAX_BYTES,
            backupCount=OLD_PARTS,
            encoding="utf-8",
            errors="backslashreplace",
        )
    except OSError as exc:
        _warn(f"The log file cannot be written, the app continues without it: {exc}")
    else:
        handler.setFormatter(_UtcFormatter(FILE_FORMAT))
        _add_handler(run, handler)
        for line in _header_lines(level, header or {}):
            _write_always(handler, line)
        run._undo.append(lambda: _write_always(handler, "End of the log."))
        _delete_old_runs(run, keep_runs)
        _start_faulthandler(run)
    if console and sys.stderr is not None:  # None: a start without a console (pythonw)
        screen = logging.StreamHandler()
        screen.setFormatter(logging.Formatter(CONSOLE_FORMAT))
        if hooks:  # the earlier hook, which runs after the log line, prints the traceback
            screen.addFilter(lambda record: record.name != UNEXPECTED)
        _add_handler(run, screen)
    if hooks:
        run._undo.append(install_error_hooks())
    _current = run
    return run


def run_files(log_dir: Path) -> list[list[Path]]:
    """The files of each run in the folder, the newest run first. In a run: the newest part
    first, the fault file last. A folder that cannot be read gives an empty list."""
    runs: dict[tuple[str, int], list[tuple[bool, int, Path]]] = {}
    try:
        found = list(Path(log_dir).glob(LOG_FILE_GLOB))
    except OSError:
        return []
    for path in found:
        m = _RUN_FILE.fullmatch(path.name)
        if m is not None:
            order = (m[3] is not None, int(m[4] or 0), path)
            runs.setdefault((m[1], int(m[2])), []).append(order)
    return [[path for *_, path in sorted(runs[key])] for key in sorted(runs, reverse=True)]


# ---------------------------------------------------------------- unexpected errors


def install_error_hooks() -> Callable[[], None]:
    """Write each unexpected error to the log (logger ``flopshot.unexpected``, CRITICAL, with the
    traceback), then call the earlier hook: ``sys.excepthook`` (the main thread, and a Qt slot or
    a Qt event handler: PySide6 calls this hook), ``threading.excepthook`` (the other threads)
    and ``sys.unraisablehook`` (for example an error in ``__del__``).

    Returns the function that restores the earlier hooks. A hook that other code installed after
    this one stays; the hook of this function then only calls the earlier hook."""
    log = logging.getLogger(UNEXPECTED)
    active = True
    old_main, old_thread, old_unraisable = (
        sys.excepthook,
        threading.excepthook,
        sys.unraisablehook,
    )

    def main_hook(exc_type: Any, exc: Any, tb: Any) -> None:
        try:
            if active and not issubclass(exc_type, KeyboardInterrupt):
                log.critical("Unexpected error", exc_info=(exc_type, exc, tb))
        finally:
            old_main(exc_type, exc, tb)

    def thread_hook(args: Any) -> None:
        try:
            if active and not issubclass(args.exc_type, SystemExit):  # a normal thread end
                name = args.thread.name if args.thread is not None else "(not known)"
                info = (args.exc_type, args.exc_value, args.exc_traceback)
                log.critical("Unexpected error, the thread %s ends", name, exc_info=info)
        finally:
            old_thread(args)

    def unraisable_hook(args: Any) -> None:
        try:
            if active:
                info = (args.exc_type, args.exc_value, args.exc_traceback)
                text = args.err_msg or "Exception ignored in"
                log.critical("%s: %s", text, _safe_repr(args.object), exc_info=info)
        finally:
            old_unraisable(args)

    sys.excepthook = main_hook
    threading.excepthook = thread_hook
    sys.unraisablehook = unraisable_hook

    def restore() -> None:
        nonlocal active
        active = False
        if sys.excepthook is main_hook:
            sys.excepthook = old_main
        if threading.excepthook is thread_hook:
            threading.excepthook = old_thread
        if sys.unraisablehook is unraisable_hook:
            sys.unraisablehook = old_unraisable

    return restore


def _safe_repr(value: object) -> str:
    try:
        return repr(value)
    except Exception:  # the object is possibly half deleted
        return f"<{type(value).__name__}>"


# ---------------------------------------------------------------- the header


def without_secrets(values: Mapping[str, object]) -> dict[str, object]:
    """The values, with ``<set>`` or ``<not set>`` for each key whose name tells a secret
    (``flopshot.secretnames``, the same rule as the problem report)."""
    return {
        str(k): secretnames.without_secrets(v, str(k), empty="<not set>") for k, v in values.items()
    }


def _header_lines(level: str, header: Mapping[str, object]) -> list[str]:
    from flopshot.storage.model import AppInfo

    app = AppInfo.current()
    lines = [
        f"FlopShot capture app {app.version}, commit {app.commit or 'not known'}",
        f"Python {platform.python_version()} on {platform.platform()}",
        f"log level {level}",
    ]
    for name, value in without_secrets(header).items():
        if isinstance(value, Mapping):
            lines += [f"{name}: {k} = {_one_line(v)}" for k, v in value.items()]
        else:
            lines.append(f"{name} = {_one_line(value)}")
    return lines


def _one_line(value: object) -> str:
    return str(value) if isinstance(value, Path) else _safe_repr(value)


# ---------------------------------------------------------------- the parts of setup


class _UtcFormatter(logging.Formatter):
    """The time in UTC with milliseconds, ISO 8601: ``2026-12-24T10:15:00.123Z``."""

    def formatTime(self, record: logging.LogRecord, datefmt: str | None = None) -> str:  # noqa: N802
        time = datetime.fromtimestamp(record.created, UTC)
        return time.isoformat(timespec="milliseconds").replace("+00:00", "Z")


class _RunFileHandler(RotatingFileHandler):
    """The log file of a run. No error of the disk stops the app or loses an old part."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self._rotate_at = 0  # after a refused rotation: the size for the next try
        self._pause_until = 0.0  # after an error of a write: the time of the next try
        self._lost = 0  # lines that are not in the file because of these errors
        self._cut = False  # the last write failed: the file possibly ends in a part of a line
        self._warned = False
        super().__init__(*args, **kwargs)

    # ------------------------------------------------------------------ rotation

    def _is_full(self, text: str) -> bool:
        """The text does not go in this part. A part always gets one line or more."""
        size = self.stream.tell()
        return size > 0 and size + len(text) >= self.maxBytes and size >= self._rotate_at

    def doRollover(self) -> None:  # noqa: N802
        """On Windows, a file that another program has open possibly cannot get a new name. Then
        all the parts keep their names and the lines continue in the same part. The next try
        comes when that part is larger by 2 %."""
        self._drop_stream()
        if self._move_parts():
            self._rotate_at = 0
        else:
            self._rotate_at = os.path.getsize(self.baseFilename) + max(1, self.maxBytes // 50)
        self.stream = self._open()

    def _move_parts(self) -> bool:
        """Give each part the next number, or change nothing. The oldest part is deleted only
        when all the other parts have their new names."""

        def part(number: int) -> str:
            return f"{self.baseFilename}.{number}" if number else self.baseFilename

        if not os.path.exists(part(0)):
            return True
        last = self.backupCount + 1
        # A number that is free: the parts after it can stay.
        free = next((n for n in range(1, last) if not os.path.exists(part(n))), last)
        moved: list[int] = []
        try:
            if free == last and os.path.exists(part(last)):  # from a rotation that was stopped
                os.remove(part(last))
            for number in range(free, 0, -1):
                os.rename(part(number - 1), part(number))
                moved.append(number)
        except OSError:
            with contextlib.suppress(OSError):  # stop at an error: do not write over a part
                for number in reversed(moved):
                    os.rename(part(number), part(number - 1))
            return False
        if free == last:
            with contextlib.suppress(OSError):
                os.remove(part(last))
        return True

    # ------------------------------------------------------------------ errors of the disk

    def _open(self) -> Any:
        """Open the file. If the folder is gone, make it again."""
        try:
            return super()._open()
        except FileNotFoundError:
            os.makedirs(os.path.dirname(self.baseFilename), exist_ok=True)
            return super()._open()

    def emit(self, record: logging.LogRecord) -> None:
        """Only an error of the file starts the pause. An error of the text of the record (also
        an ``OSError`` of an argument) is a fault in the log call: ``handleError`` shows its
        traceback on the console, and the next lines are written."""
        try:
            text = self.format(record)
        except RecursionError:  # as in the handlers of Python
            raise
        except Exception:
            self.handleError(record)
            return
        # An unexpected error does not wait: the app possibly ends now.
        paused = time.monotonic() < self._pause_until and record.levelno < logging.CRITICAL
        if self._lost and paused:
            self._lost += 1
            return
        try:
            if self._lost:
                lost = f"{self._lost} lines before this line are missing."
                warning = f"The log file could not be written: {lost}"
                self._write(self.format(_line(logging.WARNING, warning)))
                self._lost = 0
            self._write(text)
        except OSError as exc:
            self._write_failed(exc)
        except Exception:
            self.handleError(record)

    def _write(self, text: str) -> None:
        """One line in the file. ``OSError``: it is not in the file, or only a part of it."""
        if self.stream is None:
            self.stream = self._open()
        text += self.terminator
        if self._is_full(text):
            self.doRollover()
        if self._cut and self._ends_in_a_line():
            text = self.terminator + text
        self._cut = True
        self.stream.write(text)
        self.flush()
        self._cut = False

    def _ends_in_a_line(self) -> bool:
        """The file does not end with a line end."""
        with Path(self.baseFilename).open("rb") as file:
            size = file.seek(0, os.SEEK_END)
            file.seek(max(0, size - 1))
            return file.read(1) not in (b"", b"\n")

    def try_now(self) -> None:
        """No pause for the next line."""
        self._pause_until = 0.0

    def _write_failed(self, exc: OSError) -> None:
        """An error of the disk: one warning on the console for the run, not a traceback for each
        line. The file is opened again for a line after ``RETRY_S``."""
        self._lost += 1
        self._pause_until = time.monotonic() + RETRY_S
        self._drop_stream()
        if not self._warned:
            self._warned = True
            with contextlib.suppress(OSError, ValueError):
                _warn(f"The log file cannot be written now, the app continues: {exc}")

    def _drop_stream(self) -> None:
        stream, self.stream = self.stream, None
        if stream is not None:
            with contextlib.suppress(OSError):
                stream.close()


def _line(level: int, text: str) -> logging.LogRecord:
    return logging.LogRecord(__name__, level, __file__, 0, text, None, None, "setup")


def _write_always(handler: logging.Handler, text: str) -> None:
    """One INFO line in the file, also when the log level is higher."""
    if isinstance(handler, _RunFileHandler):
        handler.try_now()
    handler.handle(_line(logging.INFO, text))


def _warn(text: str) -> None:
    if sys.stderr is not None:
        print(f"WARNING {text}", file=sys.stderr, flush=True)


def _set_levels(run: AppLog, level: int) -> None:
    levels = {"": max(level, logging.INFO)}
    if level < logging.INFO:
        levels.update(dict.fromkeys(DEBUG_LOGGERS, level))
    for name, value in levels.items():
        logger = logging.getLogger(name)
        run._undo.append(lambda logger=logger, old=logger.level: logger.setLevel(old))
        logger.setLevel(value)


def _add_handler(run: AppLog, handler: logging.Handler) -> None:
    root = logging.getLogger()

    def remove() -> None:
        root.removeHandler(handler)
        handler.close()

    root.addHandler(handler)
    run._undo.append(remove)


def _delete_old_runs(run: AppLog, keep_runs: int) -> None:
    """Delete the files of the runs that are older than the newest ``keep_runs`` runs. The files
    of this run always stay, also when the clock of the computer went back."""
    others = [files for files in run_files(run.log_dir) if run.path not in files]
    for files in others[max(0, keep_runs - 1) :]:
        for path in files:
            with contextlib.suppress(OSError):  # another program has it open
                path.unlink()


def _start_faulthandler(run: AppLog) -> None:
    was_enabled = faulthandler.is_enabled()
    try:
        file = open(run.fault_path, "a", encoding="utf-8")  # noqa: SIM115 (open until close)
    except OSError as exc:
        _warn(f"The fault file cannot be written: {exc}")
        return
    faulthandler.enable(file)

    def stop() -> None:
        faulthandler.disable()
        with contextlib.suppress(OSError):
            file.close()
        if was_enabled:  # Python does not tell the earlier file; its default is stderr
            with contextlib.suppress(OSError, ValueError, RuntimeError, AttributeError):
                faulthandler.enable(sys.__stderr__)
        with contextlib.suppress(OSError):
            if run.fault_path.stat().st_size == 0:
                run.fault_path.unlink()

    run._undo.append(stop)
