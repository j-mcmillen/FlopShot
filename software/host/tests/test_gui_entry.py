"""The start with no terminal (``flopshot.gui``, the command ``flopshot-app``, issue #422).

``pythonw`` of Windows gives ``sys.stdout`` and ``sys.stderr`` the value None. The tests do the
same. They start no session: ``run`` is a fake, or an option that stops before the window.
"""

from __future__ import annotations

import importlib
import json
import logging
import subprocess
import sys
import threading
import tomllib
from pathlib import Path
from typing import Any

import pytest

from flopshot import __version__, gui

HOST = Path(__file__).resolve().parents[1]


class Messages:
    """The message function of the tests: it keeps the messages."""

    def __init__(self) -> None:
        self.shown: list[tuple[str, str, str]] = []

    def __call__(self, kind: str, text: str, details: str) -> None:
        self.shown.append((kind, text, details))


@pytest.fixture
def show() -> Messages:
    return Messages()


def start_with_no_console(argv: list[str] | None, **functions: Any) -> int:
    """Not a fixture: pytest sets ``sys.stdout`` again between a fixture and the test."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(sys, "stdout", None)
        patch.setattr(sys, "stderr", None)
        status = gui.main(argv, **functions)
        assert sys.stdout is None and sys.stderr is None  # as before the call
    return status


def test_the_command_is_in_pyproject_and_its_function_exists() -> None:
    project = tomllib.loads((HOST / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    module, _, name = project["gui-scripts"]["flopshot-app"].partition(":")
    assert getattr(importlib.import_module(module), name) is gui.main
    assert project["scripts"]["flopshot"] == "flopshot.__main__:main"  # the console command stays


def test_output_with_no_console_does_not_stop_the_app(show: Messages) -> None:
    seen: list[list[str] | None] = []

    def run(argv: list[str] | None) -> int:
        seen.append(argv)
        print("WARNING a text", flush=True)
        sys.stdout.write("text\n")
        sys.stderr.write("text\n")
        sys.stderr.flush()
        handler = logging.StreamHandler()
        handler.handleError = lambda _record: pytest.fail("logging failed")  # type: ignore
        handler.emit(logging.makeLogRecord({"msg": "a log line"}))
        return 0

    assert start_with_no_console(["--sim"], run=run, show=show) == 0
    assert seen == [["--sim"]]
    assert show.shown == []  # a normal end shows no message


def test_the_options_of_the_shortcut_go_to_the_app(
    show: Messages, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "argv", ["flopshot-app", "--port", "COM5"])
    seen: list[list[str] | None] = []
    assert start_with_no_console(None, run=seen.append, show=show) == 0  # None is the exit status 0
    assert seen == [["--port", "COM5"]]


@pytest.mark.parametrize(
    ("argv", "reason"),
    [
        (["--no-such-option"], "unrecognized arguments: --no-such-option"),
        (["--sim", "--every", "0"], "--every must be more than 0"),
    ],
)
def test_an_argument_error_is_shown(show: Messages, argv: list[str], reason: str) -> None:
    """The real parser of the app: it stops before the window."""
    assert start_with_no_console(argv, show=show) == 2
    [(kind, text, details)] = show.shown
    assert kind == "error"
    assert text == f"The app did not start. An option is not correct:\n{reason}"
    assert "usage: flopshot" in details


def test_an_exception_is_shown_with_its_traceback(show: Messages) -> None:
    def run(_argv: list[str] | None) -> int:
        print("a line before the error")
        raise RuntimeError("the port is not free")

    assert start_with_no_console([], run=run, show=show) == 1
    [(kind, text, details)] = show.shown
    assert kind == "error"
    assert "RuntimeError: the port is not free" in text
    assert "a line before the error" in details and "Traceback" in details


def test_an_exit_status_that_is_not_0_is_shown_with_the_printed_text(show: Messages) -> None:
    def run(_argv: list[str] | None) -> int:
        print("ERROR   The session cannot be played: no records")
        return 1

    assert start_with_no_console([], run=run, show=show) == 1
    [(kind, text, _)] = show.shown
    assert kind == "error" and "The session cannot be played: no records" in text


def test_an_exit_with_a_text_is_shown(show: Messages) -> None:
    def run(_argv: list[str] | None) -> int:
        sys.exit("a text of sys.exit")

    assert start_with_no_console([], run=run, show=show) == 1
    assert "a text of sys.exit" in show.shown[0][1]


@pytest.mark.parametrize("option", ["--version", "--env", "--help"])
def test_an_information_option_shows_its_text(show: Messages, option: str) -> None:
    assert start_with_no_console([option], show=show) == 0
    [(kind, text, _)] = show.shown
    assert kind == "info"
    assert ("usage: flopshot" if option == "--help" else __version__) in text


# The code of the new process. argv[1] is the file for its results.
_CHILD = """
import json, logging, sys, warnings
from flopshot import gui

no_stdout = sys.stdout is None and sys.stderr is None
shown = []

def run(argv):
    warnings.warn("a warning")
    logging.basicConfig(level=logging.INFO)
    logging.info("a log line")
    raise RuntimeError("the start failed")

status = gui.main([], run=run, show=lambda *message: shown.append(message))
with open(sys.argv[1], "w", encoding="utf-8") as f:
    json.dump({"no_stdout": no_stdout, "status": status, "shown": shown}, f)
"""


def test_a_real_process_with_no_console(tmp_path: Path) -> None:
    """On Windows: ``pythonw``. On other systems: a process with the outputs closed, for which
    Python also gives None."""
    result = tmp_path / "result.json"
    args = ["-c", _CHILD, str(result)]
    if sys.platform == "win32":
        command = [str(Path(sys.executable).with_name("pythonw.exe")), *args]
    else:
        command = ["sh", "-c", 'exec "$0" "$@" >&- 2>&-', sys.executable, *args]
    subprocess.run(command, timeout=60, check=True)
    found = json.loads(result.read_text(encoding="utf-8"))
    if sys.platform != "win32":  # Windows can give the process the outputs of the test run
        assert found["no_stdout"]
    assert found["status"] == 1
    [(kind, text, details)] = found["shown"]
    assert kind == "error" and "RuntimeError: the start failed" in text
    assert "a warning" in details and "a log line" in details


def test_an_information_option_with_a_terminal_only_prints(
    show: Messages, capsys: pytest.CaptureFixture[str]
) -> None:
    assert gui.main(["--version"], show=show) == 0
    assert __version__ in capsys.readouterr().out
    assert show.shown == []


def test_a_stream_that_cannot_write_does_not_stop_the_app(
    show: Messages, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    closed = (tmp_path / "closed.txt").open("w")
    closed.close()
    monkeypatch.setattr(sys, "stdout", closed)
    monkeypatch.setattr(sys, "stderr", closed)
    assert gui.main([], run=lambda _argv: print("text", flush=True), show=show) == 0


def test_the_kept_text_has_a_limit_and_keeps_the_end() -> None:
    kept = gui.KeptText(limit=100)
    stream = gui.KeepingStream(kept, None)

    def write() -> None:
        for _ in range(200):
            stream.write("0123456789")

    threads = [threading.Thread(target=write) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    stream.write("END")
    assert len(kept.get()) == 100 and kept.get().endswith("END")


def test_the_message_window_shows_the_text_as_plain_text() -> None:
    """The real QMessageBox on the offscreen platform. A timer closes it."""
    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtWidgets import QApplication, QMessageBox

    app = QApplication.instance() or QApplication(["test"])
    seen: list[tuple[str, str, Qt.TextFormat]] = []

    def close() -> None:
        box = QApplication.activeModalWidget()
        if not isinstance(box, QMessageBox):
            QTimer.singleShot(20, close)
            return
        seen.append((box.text(), box.detailedText(), box.textFormat()))
        box.accept()

    QTimer.singleShot(0, close)
    gui.show_message("error", "a <b>text</b>", "details")
    assert seen == [("a <b>text</b>", "details", Qt.TextFormat.PlainText)]
    del app
