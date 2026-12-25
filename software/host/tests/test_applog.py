"""The log file of the app (``flopshot.applog``, issue #423). Each log is in a temporary folder:
never the log folder of the user."""

from __future__ import annotations

import faulthandler
import io
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from flopshot import __version__, applog

NOW = datetime(2026, 12, 24, 10, 15, 0, tzinfo=UTC)
LINE = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z (\w+) (\S+) ([\w.]+): (.*)")

Setup = Callable[..., applog.AppLog]


@pytest.fixture
def setup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Setup]:
    """``applog.setup`` in ``tmp_path/logs``. The log is closed at the end of the test."""

    def no_default() -> Path:
        raise AssertionError("a test must not use the log folder of the user")

    monkeypatch.setattr(applog, "default_log_dir", no_default)

    def make(**kwargs: Any) -> applog.AppLog:
        return applog.setup(**{"log_dir": tmp_path / "logs", "console": False, **kwargs})

    yield make
    log = applog.current()
    if log is not None:
        log.close()


def text_of(log: applog.AppLog) -> str:
    return log.path.read_text(encoding="utf-8")


def state() -> tuple[Any, ...]:
    root = logging.getLogger()
    levels = tuple(logging.getLogger(n).level for n in ("", *applog.DEBUG_LOGGERS))
    hooks = (sys.excepthook, threading.excepthook, sys.unraisablehook)
    return (list(root.handlers), levels, hooks, faulthandler.is_enabled())


def test_the_default_folder_is_next_to_the_data(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Path, "home", lambda: Path("H"))
    assert applog.default_log_dir() == Path("H") / "FlopShot" / "logs"


def test_the_file_name_has_the_utc_start_time_and_the_process(setup: Setup) -> None:
    local = datetime(2026, 12, 24, 11, 15, 0, tzinfo=timezone(timedelta(hours=1)))
    assert applog.run_file_name(local, 12) == "flopshot-20261224T101500Z-p12.log"
    log = setup(now=NOW)
    assert log.path == log.log_dir / f"flopshot-20261224T101500Z-p{os.getpid()}.log"
    assert log.fault_path.name == f"flopshot-20261224T101500Z-p{os.getpid()}.fault.log"
    assert applog.current() is log
    assert log.files() == [log.path, log.fault_path]


@pytest.mark.parametrize("level", ["info", "error"])
def test_the_header_is_in_the_file_at_each_level(setup: Setup, level: str) -> None:
    header = {"options": {"sim": True, "data_root": Path("D")}, "settings": {"setup": "a\nb"}}
    log = setup(level=level, header=header)
    logging.getLogger("flopshot.x").warning("after the header")
    lines = text_of(log).splitlines()
    found = [LINE.fullmatch(line) for line in lines]
    assert all(found), lines
    texts = [m[4] for m in found if m]
    assert texts[0].startswith(f"FlopShot capture app {__version__}, commit ")
    assert texts[1].startswith("Python 3.")
    assert texts[2:6] == [
        f"log level {level}",
        "options: sim = True",
        "options: data_root = D",
        r"settings: setup = 'a\nb'",
    ]
    assert texts[6:] == (["after the header"] if level == "info" else [])


def test_a_secret_is_not_in_the_header(setup: Setup) -> None:
    settings = {
        "gemini_api_key": "S1",
        "password": "",
        "vlm": json.dumps({"backend": "x", "api_key": "S2", "more": [{"token": "S3"}]}),
        "tee_watch": '{"monkey": 1}',
        "players": "Alex",
    }
    text = text_of(setup(header={"settings": settings}))
    assert not re.search(r"S[123]", text)
    assert "gemini_api_key = '<set>'" in text and "password = '<not set>'" in text
    assert '"backend": "x"' in text and '"monkey": 1' in text and "players = 'Alex'" in text


@pytest.mark.parametrize("level", applog.LEVELS)
def test_the_level_selects_the_lines(setup: Setup, level: str) -> None:
    log = setup(level=level)
    for name in applog.LEVELS:
        logging.getLogger("flopshot.x").log(getattr(logging, name.upper()), "line-%s", name)
    logging.getLogger("other").debug("line-other")  # a debug line of another package never comes
    want = list(applog.LEVELS[applog.LEVELS.index(level) :])
    assert re.findall(r"line-(\w+)", text_of(log)) == want


def test_an_unknown_level_is_refused(setup: Setup) -> None:
    before = state()
    with pytest.raises(ValueError, match="debug, info, warning, error"):
        setup(level="loud")
    assert state() == before


def test_the_file_rotates_and_keeps_three_old_parts(
    setup: Setup, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(applog, "MAX_BYTES", 2000)
    log = setup()
    for n in range(200):
        logging.getLogger("flopshot.x").info("line %d %s", n, "x" * 50)
    parts = [log.path, *(log.path.with_name(f"{log.path.name}.{n}") for n in (1, 2, 3))]
    assert log.files() == [*parts, log.fault_path]
    assert applog.run_files(log.log_dir) == [log.files()]
    assert all(p.stat().st_size <= 2000 for p in parts)
    kept = [int(n) for p in reversed(parts) for n in re.findall(r"line (\d+)", p.read_text())]
    assert kept == list(range(kept[0], 200))  # the newest lines, without a hole
    assert applog.MAX_BYTES == 2000 and len(kept) > 30


def test_a_part_that_cannot_get_a_new_name_loses_no_line(
    setup: Setup, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Windows: another program has the file open."""
    monkeypatch.setattr(applog, "MAX_BYTES", 2000)
    log = setup()

    def refuse(*_args: Any) -> None:
        raise PermissionError("in use")

    monkeypatch.setattr(os, "rename", refuse)
    for n in range(60):
        logging.getLogger("flopshot.x").info("line %d %s", n, "x" * 50)
    assert [int(n) for n in re.findall(r"line (\d+)", text_of(log))] == list(range(60))


def write_lines(first: int, last: int) -> None:
    for n in range(first, last):
        logging.getLogger("flopshot.x").info("line %d %s", n, "x" * 50)


def lines_on_disk(log: applog.AppLog) -> list[int]:
    """The numbers of the lines of all the parts, the oldest part first."""
    texts = [p.read_text("utf-8") for p in reversed(log.files()) if p != log.fault_path]
    return [int(n) for text in texts for n in re.findall(r"line (\d+)", text)]


@pytest.mark.parametrize("blocked", [0, 1, 2, 3])
def test_a_refused_rotation_loses_no_old_part(
    setup: Setup, monkeypatch: pytest.MonkeyPatch, blocked: int
) -> None:
    """Windows: another program has one part open (0: the newest one). The old parts are there
    before the refusal. When the program closes the file, the rotation operates again."""
    monkeypatch.setattr(applog, "MAX_BYTES", 2000)
    log = setup()
    write_lines(0, 100)
    before = lines_on_disk(log)
    assert len(log.files()) == 5 and before == list(range(before[0], 100))
    in_use = log.files()[blocked]
    rename = os.rename

    def refuse(source: str, target: str) -> None:
        if in_use in (Path(source), Path(target)):
            raise PermissionError("in use")
        rename(source, target)

    monkeypatch.setattr(os, "rename", refuse)
    write_lines(100, 160)
    assert lines_on_disk(log) == list(range(before[0], 160))
    assert log.path.stat().st_size > 4000

    monkeypatch.setattr(os, "rename", rename)
    write_lines(160, 300)
    after = lines_on_disk(log)
    assert after == list(range(after[0], 300)) and after[0] > before[0]
    assert len(log.files()) == 5
    assert all(p.stat().st_size <= 2000 for p in log.files())


def test_a_refused_rotation_does_not_try_again_for_each_line(
    setup: Setup, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(applog, "MAX_BYTES", 20_000)
    log = setup()
    tries: list[int] = []

    def refuse(*_args: Any) -> None:
        tries.append(1)
        raise PermissionError("in use")

    monkeypatch.setattr(os, "rename", refuse)
    write_lines(0, 400)
    size = log.path.stat().st_size
    assert lines_on_disk(log) == list(range(400))
    assert 1 < len(tries) <= (size - 20_000) / 400 + 1  # one try for each 2 % of 20 kB


def make_run(folder: Path, day: int, pid: int = 7) -> list[Path]:
    name = f"flopshot-202611{day:02d}T000000Z-p{pid}"
    files = [folder / f"{name}{end}" for end in (".log", ".log.1", ".log.2", ".fault.log")]
    for path in files:
        path.write_text("old", encoding="utf-8")
    return files


def test_the_start_deletes_the_runs_older_than_the_newest_20(setup: Setup, tmp_path: Path) -> None:
    folder = tmp_path / "logs"
    folder.mkdir()
    old = [make_run(folder, day) for day in range(1, 26)]
    others = [folder / "flopshot-notes.log", folder / "flopshot-20261101T000000Z-p7.log.bak"]
    for path in others:
        path.write_text("a file of the user", encoding="utf-8")
    log = setup(now=NOW)
    runs = applog.run_files(folder)
    assert runs == [log.files(), *reversed(old[6:])]
    assert len(runs) == 20
    assert not any(p.exists() for files in old[:6] for p in files)
    assert all(p.exists() for p in others)


def test_a_clock_that_went_back_does_not_delete_this_run(setup: Setup, tmp_path: Path) -> None:
    folder = tmp_path / "logs"
    folder.mkdir()
    newer = [make_run(folder, day) for day in (1, 2, 3)]
    log = setup(now=datetime(2020, 1, 1, tzinfo=UTC), keep_runs=2)
    assert applog.run_files(folder) == [newer[2], log.files()]


def test_run_files_without_a_folder(tmp_path: Path) -> None:
    assert applog.run_files(tmp_path / "nothing") == []


def raised(error: BaseException) -> tuple[Any, Any, Any]:
    try:
        raise error
    except BaseException as exc:
        return type(exc), exc, exc.__traceback__


def test_an_error_of_the_main_thread_is_in_the_file_and_the_earlier_hook_runs(
    setup: Setup, monkeypatch: pytest.MonkeyPatch
) -> None:
    earlier: list[Any] = []
    monkeypatch.setattr(sys, "excepthook", lambda *args: earlier.append(args))
    log = setup()
    info = raised(ValueError("bad thing"))
    sys.excepthook(*info)
    text = text_of(log)
    assert "CRITICAL MainThread flopshot.unexpected: Unexpected error" in text
    assert "Traceback (most recent call last)" in text and "ValueError: bad thing" in text
    assert earlier == [info]
    sys.excepthook(*raised(KeyboardInterrupt()))
    assert text_of(log) == text  # Ctrl+C is not an error
    assert len(earlier) == 2


def test_an_error_of_another_thread_is_in_the_file(
    setup: Setup, monkeypatch: pytest.MonkeyPatch
) -> None:
    earlier: list[str] = []
    monkeypatch.setattr(threading, "excepthook", lambda args: earlier.append(str(args.exc_value)))
    log = setup()

    def work(error: BaseException) -> None:
        raise error

    for error in (RuntimeError("in a thread"), SystemExit()):
        thread = threading.Thread(target=work, args=(error,), name="worker-1")
        thread.start()
        thread.join()
    text = text_of(log)
    assert "CRITICAL worker-1 flopshot.unexpected: Unexpected error, the thread worker-1" in text
    assert "RuntimeError: in a thread" in text
    assert text.count("CRITICAL") == 1  # SystemExit is a normal end of a thread
    assert earlier == ["in a thread", ""]


def test_an_unraisable_error_is_in_the_file(setup: Setup, monkeypatch: pytest.MonkeyPatch) -> None:
    earlier: list[str] = []
    monkeypatch.setattr(sys, "unraisablehook", lambda args: earlier.append(str(args.exc_value)))
    log = setup()

    class Bad:
        def __del__(self) -> None:
            raise OSError("in del")

    Bad()
    text = text_of(log)
    assert "CRITICAL MainThread flopshot.unexpected: " in text and "Bad.__del__" in text
    assert "OSError: in del" in text
    assert earlier == ["in del"]


def test_close_restores_the_state(setup: Setup) -> None:
    before = state()
    log = setup(level="debug", console=True)
    assert state() != before
    log.close()
    assert state() == before
    assert applog.current() is None
    assert log.files() == [log.path]  # the empty fault file is deleted
    assert text_of(log).endswith("End of the log.\n")
    log.close()  # a second call does nothing
    assert state() == before


def test_a_second_setup_closes_the_first(setup: Setup) -> None:
    before = state()
    first = setup(now=NOW)
    second = setup(now=NOW + timedelta(seconds=1))
    logging.getLogger("flopshot.x").warning("one time")
    assert "one time" not in text_of(first) and text_of(second).count("one time") == 1
    first.close()
    assert applog.current() is second
    second.close()
    assert state() == before


def test_close_keeps_a_hook_that_came_later(setup: Setup, monkeypatch: pytest.MonkeyPatch) -> None:
    earlier: list[Any] = []
    monkeypatch.setattr(sys, "excepthook", lambda *args: earlier.append(args))
    log = setup()
    ours = sys.excepthook

    def later(*args: Any) -> None:
        ours(*args)

    sys.excepthook = later
    log.close()
    assert sys.excepthook is later
    sys.excepthook(*raised(ValueError("after the close")))
    assert len(earlier) == 1 and "after the close" not in text_of(log)


def test_without_hooks_the_hooks_stay(setup: Setup) -> None:
    hooks = state()[2]
    setup(hooks=False)
    assert state()[2] == hooks


def test_a_folder_that_cannot_be_written_does_not_stop_the_app(
    setup: Setup, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    before = state()
    (tmp_path / "file").write_text("not a folder", encoding="utf-8")
    log = setup(log_dir=tmp_path / "file" / "logs", console=True, level="error")
    logging.getLogger("flopshot.x").error("still on the console")
    err = capsys.readouterr().err
    assert "WARNING The log file cannot be written" in err and "still on the console" in err
    assert log.files() == []
    log.close()
    assert state() == before


def test_the_console_has_the_lines_and_one_traceback(
    setup: Setup, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The earlier hook prints the traceback of an unexpected error; the log line does not
    print it one more time."""
    screen = io.StringIO()
    monkeypatch.setattr(sys, "stderr", screen)
    monkeypatch.setattr(sys, "excepthook", sys.__excepthook__)
    setup(console=True)
    logging.getLogger("flopshot.x").info("hello")
    logging.getLogger("flopshot.x").debug("too low")
    sys.excepthook(*raised(ValueError("bad thing")))
    text = screen.getvalue()
    assert " INFO flopshot.x: hello" in text and "too low" not in text
    assert text.count("ValueError: bad thing") == 1


def test_a_start_without_a_console(setup: Setup, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "stderr", None)
    log = setup(console=True)
    logging.getLogger("flopshot.x").info("hello")
    assert "hello" in text_of(log)


def test_a_crash_of_the_process_is_in_the_fault_file(tmp_path: Path) -> None:
    code = (
        "import os, sys; from pathlib import Path; from flopshot import applog; "
        "applog.setup(Path(sys.argv[1]), console=False); os.abort()"
    )
    src = str(Path(applog.__file__).parents[1])
    env = dict(os.environ, PYTHONPATH=src)
    done = subprocess.run(
        [sys.executable, "-c", code, str(tmp_path)], env=env, capture_output=True, timeout=60
    )
    assert done.returncode != 0
    (files,) = applog.run_files(tmp_path)
    assert [p.name.endswith(".fault.log") for p in files] == [False, True]
    assert "Fatal Python error: Aborted" in files[1].read_text(encoding="utf-8")


# ---------------------------------------------------------------- errors of the disk


class BadStream(io.StringIO):
    """A file on a full disk."""

    def flush(self) -> None:
        raise OSError(28, "No space left on device")

    def close(self) -> None:
        was_open = not self.closed
        super().close()
        if was_open:
            raise OSError(28, "No space left on device")


def file_handler() -> applog._RunFileHandler:
    [found] = [h for h in logging.getLogger().handlers if isinstance(h, applog._RunFileHandler)]
    return found


@pytest.mark.parametrize("name", ["flush", "close"])
def test_close_continues_after_an_error_of_the_disk(
    setup: Setup, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], name: str
) -> None:
    before = state()
    log = setup(level="debug", console=True)

    def fail() -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(file_handler(), name, fail)
    log.close()
    assert state() == before
    assert applog.current() is None
    assert log.files() == [log.path]
    err = capsys.readouterr().err
    assert "WARNING The" in err and "No space left" in err and "Traceback" not in err


def test_a_full_disk_gives_one_warning_and_the_log_continues_later(
    setup: Setup, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    log = setup()
    write_lines(0, 3)
    handler = file_handler()
    monkeypatch.setattr(handler, "_builtin_open", lambda *_a, **_k: BadStream())
    handler._drop_stream()
    write_lines(3, 50)
    err = capsys.readouterr().err
    assert err.count("WARNING") == 1 and "Traceback" not in err and "No space left" in err
    assert lines_on_disk(log) == [0, 1, 2]

    monkeypatch.setattr(applog, "RETRY_S", 0.0)
    handler.try_now()
    write_lines(50, 60)  # the disk is still full
    monkeypatch.setattr(handler, "_builtin_open", open)
    write_lines(60, 63)
    assert lines_on_disk(log) == [0, 1, 2, 60, 61, 62]
    assert "57 lines before this line are missing" in text_of(log)
    assert capsys.readouterr().err == ""  # one warning for the run


def test_after_an_error_the_next_try_comes_later(
    setup: Setup, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup()
    handler = file_handler()
    tries: list[int] = []

    def bad(*_args: Any, **_kwargs: Any) -> BadStream:
        tries.append(1)
        return BadStream()

    monkeypatch.setattr(handler, "_builtin_open", bad)
    handler._drop_stream()
    write_lines(0, 50)
    assert len(tries) == 1


def bad_disk(monkeypatch: pytest.MonkeyPatch) -> applog._RunFileHandler:
    """The disk of the log is full from now on. ``setattr(handler, "_builtin_open", open)`` makes
    it good again."""
    handler = file_handler()
    monkeypatch.setattr(handler, "_builtin_open", lambda *_a, **_k: BadStream())
    handler._drop_stream()
    return handler


def test_after_the_line_of_the_missing_lines_the_log_is_normal(
    setup: Setup, monkeypatch: pytest.MonkeyPatch
) -> None:
    log = setup()
    handler = bad_disk(monkeypatch)
    write_lines(0, 5)
    monkeypatch.setattr(handler, "_builtin_open", open)
    handler.try_now()
    write_lines(5, 10)
    assert lines_on_disk(log) == list(range(5, 10))
    assert re.findall(r"(\d+) lines before this line are missing", text_of(log)) == ["5"]


def test_an_unexpected_error_does_not_wait_for_the_end_of_the_pause(
    setup: Setup, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "excepthook", lambda *_args: None)
    log = setup()
    handler = bad_disk(monkeypatch)
    write_lines(0, 3)
    logging.getLogger("x").critical("the disk is still full")
    monkeypatch.setattr(handler, "_builtin_open", open)
    write_lines(3, 6)  # the pause of 30 s
    assert lines_on_disk(log) == []
    sys.excepthook(ValueError, ValueError("THE CRASH"), None)
    write_lines(6, 8)
    assert lines_on_disk(log) == [6, 7]
    lines = text_of(log).splitlines()
    [at] = [i for i, line in enumerate(lines) if "CRITICAL" in line]
    assert "7 lines before this line are missing" in lines[at - 1]
    assert "ValueError: THE CRASH" in text_of(log) and text_of(log).count("missing") == 1
    assert capsys.readouterr().err.count("WARNING The log file") == 1


class CutStream:
    """A file on a disk that becomes full in a write: only the first bytes go in the file."""

    def __init__(self, path: str, eol: str, end: int | None) -> None:
        self.file = Path(path).open("ab")  # noqa: SIM115 (the handler closes it)
        self.eol, self.end = eol, end

    def tell(self) -> int:
        return self.file.tell()

    def write(self, text: str) -> None:
        self.file.write(text.replace("\n", self.eol).encode()[: self.end])
        self.file.flush()
        raise OSError(28, "No space left on device")

    def flush(self) -> None:
        pass

    def close(self) -> None:
        self.file.close()


@pytest.mark.parametrize("eol", ["\n", "\r\n"], ids=["lf", "crlf"])
@pytest.mark.parametrize("end", [0, 10, -10, -2, -1, None])
def test_a_line_after_a_failed_write_starts_on_a_new_line(
    setup: Setup, monkeypatch: pytest.MonkeyPatch, end: int | None, eol: str
) -> None:
    """The start of the lost line stays in the file (``end``: the part of it)."""
    log = setup()
    handler = file_handler()

    def open_good(*args: Any, **kwargs: Any) -> Any:
        return open(*args, **kwargs, newline=eol)

    monkeypatch.setattr(handler, "_builtin_open", open_good)
    handler._drop_stream()
    log.path.write_bytes(b"")
    write_lines(0, 2)
    handler._drop_stream()
    monkeypatch.setattr(handler, "_builtin_open", lambda path, *_a, **_k: CutStream(path, eol, end))
    write_lines(2, 3)
    monkeypatch.setattr(handler, "_builtin_open", open_good)
    handler.try_now()
    write_lines(3, 5)
    lines = log.path.read_bytes().decode().split(eol)
    assert lines.pop() == ""
    at = next(i for i, line in enumerate(lines) if "1 lines before this line are missing" in line)
    good = [*lines[:2], *lines[at:]]
    assert all(LINE.fullmatch(line) for line in good) and len(good) == 5
    # Between them: only the part of the lost line, and no empty line.
    assert at == (2 if end == 0 else 3)


@pytest.fixture
def fault_files(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    """The open fault files. ``applog`` opens only this file with ``open``: the log file is open
    in the handler."""
    files: list[Any] = []

    def open_and_keep(*args: Any, **kwargs: Any) -> Any:
        files.append(open(*args, **kwargs))  # noqa: SIM115 (applog closes it)
        return files[-1]

    monkeypatch.setattr(applog, "open", open_and_keep, raising=False)
    return files


def close_the_files(fault_files: list[Any]) -> None:
    """Close the two files of the run, but not the log: Windows does not delete a file that is
    open, thus the log folder can go away only when the files are closed (for example a drive
    that is removed)."""
    file_handler()._drop_stream()
    [fault_file] = fault_files
    faulthandler.disable()
    fault_file.close()


def test_a_log_folder_that_is_deleted_is_made_again(
    setup: Setup,
    fault_files: list[Any],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(applog, "MAX_BYTES", 2000)
    log = setup()
    write_lines(0, 3)
    close_the_files(fault_files)
    shutil.rmtree(log.log_dir)
    assert not log.log_dir.exists()
    write_lines(3, 60)
    found = lines_on_disk(log)
    assert found == list(range(found[0], 60))
    assert capsys.readouterr().err == ""


@pytest.mark.parametrize(
    "files_are_open",
    [
        False,
        pytest.param(
            True,
            marks=pytest.mark.skipif(
                os.name == "nt",
                reason="Windows refuses this deletion: "
                "test_windows_does_not_delete_the_log_folder_of_a_run",
            ),
        ),
    ],
)
def test_a_log_folder_that_cannot_be_made_again_gives_one_warning(
    setup: Setup,
    fault_files: list[Any],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    files_are_open: bool,
) -> None:
    """With open files, the app sees the error only at the next rotation."""
    monkeypatch.setattr(applog, "MAX_BYTES", 2000)
    log = setup()
    if not files_are_open:
        close_the_files(fault_files)
    shutil.rmtree(log.log_dir)
    log.log_dir.write_text("a file in the place of the folder", "utf-8")
    write_lines(0, 60)
    err = capsys.readouterr().err
    assert err.count("WARNING") == 1 and "Traceback" not in err
    before = applog.current()
    log.close()
    assert before is log and applog.current() is None


@pytest.mark.skipif(os.name != "nt", reason="only Windows refuses to delete an open file")
def test_windows_does_not_delete_the_log_folder_of_a_run(setup: Setup) -> None:
    log = setup()
    write_lines(0, 3)
    for path in (log.path, log.fault_path):
        with pytest.raises(PermissionError):
            path.unlink()
    with pytest.raises(PermissionError):
        shutil.rmtree(log.log_dir)
    write_lines(3, 6)
    assert lines_on_disk(log) == list(range(6))
    assert log.files() == [log.path, log.fault_path]


class BadText:
    """An argument of a log call that cannot make its text."""

    def __init__(self, error: Exception) -> None:
        self.error = error

    def __str__(self) -> str:
        raise self.error


@pytest.mark.parametrize("error", [TypeError("no text"), OSError(2, "the device is gone")])
@pytest.mark.parametrize("paused", [False, True])
def test_a_bad_log_call_still_gives_its_traceback(
    setup: Setup,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    error: Exception,
    paused: bool,
) -> None:
    """It is not an error of the disk, also when it is an ``OSError``: no pause, no lost line."""
    log = setup()
    if paused:
        handler = bad_disk(monkeypatch)
        write_lines(0, 1)
        monkeypatch.setattr(handler, "_builtin_open", open)
        assert "WARNING" in capsys.readouterr().err
    # Not through the logger: the handler of pytest raises this error.
    bad = logging.LogRecord("x", logging.INFO, "f", 1, "%s", (BadText(error),), None)
    file_handler().handle(bad)
    err = capsys.readouterr().err
    assert "Traceback" in err and str(error) in err and "WARNING" not in err
    if paused:
        file_handler().try_now()
    write_lines(1, 5)
    assert lines_on_disk(log) == [1, 2, 3, 4]
    assert re.findall(r"(\d+) lines before", text_of(log)) == (["1"] if paused else [])


def test_a_relative_log_folder_becomes_absolute(
    setup: Setup, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    log = setup(log_dir=Path("L"))
    assert log.log_dir == Path(os.path.abspath(tmp_path)) / "L"
    assert log.log_dir.is_absolute() and log.path.parent == log.log_dir and log.path.is_file()
