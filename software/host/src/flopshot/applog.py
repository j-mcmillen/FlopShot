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
import json
import logging
import os
import platform
import re
import sys
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

#: The files of all the runs in the log folder: the log files, their old parts, the fault files.
LOG_FILE_GLOB = "flopshot-*.log*"
#: The levels of the option ``--log-level``.
LEVELS = ("debug", "info", "warning", "error")
DEFAULT_LEVEL = "info"
#: A part of the log file has at most this size; a run keeps at most this number of old parts.
MAX_BYTES = 5_000_000
OLD_PARTS = 3
KEEP_RUNS = 20

FILE_FORMAT = "%(asctime)s %(levelname)s %(threadName)s %(name)s: %(message)s"
CONSOLE_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"
#: The logger of the unexpected errors.
UNEXPECTED = "flopshot.unexpected"
#: The level ``debug`` applies to these loggers only. The other packages stay at ``info``: their
#: debug lines can have complete requests (for example the images for the VLM labeller).
DEBUG_LOGGERS = ("flopshot", "qt")

_RUN_FILE = re.compile(r"flopshot-(\d{8}T\d{6}Z)-p(\d+)(\.fault)?\.log(?:\.(\d+))?")
_SECRET_NAME = re.compile(
    r"api.?key|access.?key|private.?key|(^|[^a-z])key$|passw|passphrase|secret|token|credential",
    re.IGNORECASE,
)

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
        parts = [self.path.with_name(f"{self.path.name}.{n}") for n in range(1, OLD_PARTS + 1)]
        return [p for p in (self.path, *parts, self.fault_path) if p.is_file()]

    def close(self) -> None:
        """Restore the handlers, the levels, the hooks and ``faulthandler``. A second call does
        nothing."""
        global _current
        while self._undo:
            self._undo.pop()()
        if _current is self:
            _current = None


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
    """The values, with ``<set>`` or ``<not set>`` for each key whose name tells an API key, a
    password or a token. Mappings and JSON texts in the values are examined too: the settings
    store keeps some settings as a JSON text."""
    return {str(k): _without_secret(str(k), v) for k, v in values.items()}


def _without_secret(name: str, value: object) -> object:
    if _SECRET_NAME.search(name):
        return "<set>" if value else "<not set>"
    if isinstance(value, Mapping):
        return without_secrets(value)
    if isinstance(value, list | tuple):
        return [_without_secret("", item) for item in value]
    if isinstance(value, str) and value.lstrip()[:1] in ("{", "["):
        try:
            inner = json.loads(value)
        except (ValueError, RecursionError):
            return value
        return json.dumps(_without_secret("", inner), ensure_ascii=False)
    return value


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
    def doRollover(self) -> None:  # noqa: N802
        """On Windows, a file that another program has open possibly cannot get a new name. Then
        the lines continue in the same part (without this, they would be lost)."""
        try:
            super().doRollover()
        except OSError:
            if self.stream is None:
                self.stream = self._open()


def _write_always(handler: logging.Handler, text: str) -> None:
    """One INFO line in the file, also when the log level is higher."""
    handler.handle(
        logging.LogRecord(__name__, logging.INFO, __file__, 0, text, None, None, "setup")
    )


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
        file.close()
        if was_enabled:  # Python does not tell the earlier file; its default is stderr
            with contextlib.suppress(OSError, ValueError, RuntimeError, AttributeError):
                faulthandler.enable(sys.__stderr__)
        with contextlib.suppress(OSError):
            if run.fault_path.stat().st_size == 0:
                run.fault_path.unlink()

    run._undo.append(stop)
