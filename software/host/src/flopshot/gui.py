"""Start of the capture app with no terminal: the command ``flopshot-app`` (issue #422).

``flopshot-app`` is an entry of ``[project.gui-scripts]``. On Windows it runs with ``pythonw``:
there is no console, and ``sys.stdout`` and ``sys.stderr`` can be None. A text of ``print``,
``argparse`` or ``logging`` then goes nowhere, and the app stops with no sign for the user.

This module calls the same ``main`` as the command ``flopshot``, with the same options, and:

- gives ``sys.stdout`` and ``sys.stderr`` a stream that keeps the last part of the text in memory
  (and also writes it to the original stream, if there is one);
- shows a message window when the start stops with an argument error, an exception or an exit
  status that is not 0;
- shows the text of ``--version``, ``--env`` and ``--help`` in a message window when there is no
  terminal.

It writes no log file. Qt is imported only when a message is shown.
"""

from __future__ import annotations

import contextlib
import io
import sys
import threading
import traceback
from collections.abc import Callable, Sequence
from typing import Literal, TextIO

TITLE = "FlopShot"
KEEP_CHARS = 20_000  # the text in memory: the log lines of a long session must not fill it
SHOWN_LINES = 10

Kind = Literal["error", "info"]
#: Shows a message to the user and waits until the user closes it: (kind, text, details).
#: ``details`` is a longer text, or "".
ShowMessage = Callable[[Kind, str, str], None]
RunMain = Callable[[list[str] | None], int | None]


class KeptText:
    """The last ``limit`` characters of a text. More than one thread can write."""

    def __init__(self, limit: int = KEEP_CHARS) -> None:
        self._limit = limit
        self._text = ""
        self._lock = threading.RLock()

    def add(self, text: str) -> None:
        with self._lock:
            self._text = (self._text + text)[-self._limit :]

    def get(self) -> str:
        with self._lock:
            return self._text.strip()


class KeepingStream(io.TextIOBase):
    """A text stream that keeps the text and gives it to the original stream, if there is one."""

    def __init__(self, kept: KeptText, original: TextIO | None) -> None:
        self._kept = kept
        self._original = original

    def writable(self) -> bool:
        return True

    def write(self, text: str) -> int:
        self._kept.add(text)
        if self._original is not None:
            # A stream that cannot write (no console behind it) must not stop the app.
            with contextlib.suppress(OSError, ValueError):
                self._original.write(text)
        return len(text)

    def flush(self) -> None:
        if self._original is not None:
            with contextlib.suppress(OSError, ValueError):
                self._original.flush()


def show_message(kind: Kind, text: str, details: str = "") -> None:
    """The message window. If Qt cannot show it, Windows shows it without Qt."""
    try:
        _show_with_qt(kind, text, details)
    except Exception:  # for example: a file of Qt is missing, which is also the start error
        if sys.platform != "win32":
            raise
        import ctypes

        icon = 0x10 if kind == "error" else 0x40  # MB_ICONERROR, MB_ICONINFORMATION
        ctypes.windll.user32.MessageBoxW(None, f"{text}\n\n{details}".strip(), TITLE, icon)


def _show_with_qt(kind: Kind, text: str, details: str) -> None:
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QMessageBox

    app = QApplication.instance() or QApplication([TITLE])
    icon = QMessageBox.Icon.Critical if kind == "error" else QMessageBox.Icon.Information
    box = QMessageBox(icon, TITLE, text, QMessageBox.StandardButton.Ok)
    box.setTextFormat(Qt.TextFormat.PlainText)  # a "<" of the text is not HTML
    box.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    if details:
        box.setDetailedText(details)
    box.exec()
    del app  # the reference keeps the application until the window is closed


def _run_app_main(argv: list[str] | None) -> int | None:
    # Imported here: a fault of the import is also shown to the user.
    from flopshot.__main__ import main as app_main

    return app_main(argv)


def _last_lines(text: str) -> str:
    return "\n".join(text.splitlines()[-SHOWN_LINES:])


def main(
    argv: Sequence[str] | None = None,
    *,
    run: RunMain = _run_app_main,
    show: ShowMessage = show_message,
) -> int:
    """Start the app and show each start error in a window. Returns the exit status.

    ``run`` is the ``main`` of the app, ``show`` shows a message: a test gives its own.
    """
    options = list(sys.argv[1:] if argv is None else argv)
    kept = KeptText()
    old_out, old_err = sys.stdout, sys.stderr
    sys.stdout = KeepingStream(kept, old_out)
    sys.stderr = KeepingStream(kept, old_err)
    try:
        try:
            # --env returns 0, as a normal end of the app does: only the option tells that the
            # printed text is the result.
            text_is_result = "--env" in options
            status = run(options) or 0
        except SystemExit as exc:  # argparse: 0 for --version and --help, 2 for an error
            if isinstance(exc.code, str):
                print(exc.code, file=sys.stderr)
            status = exc.code if isinstance(exc.code, int) else int(exc.code is not None)
            text_is_result = status == 0
            if status == 2:
                printed = kept.get()
                reason = printed.rpartition(": error: ")[2] or "unknown"
                show(
                    "error", f"The app did not start. An option is not correct:\n{reason}", printed
                )
                return status
        except Exception as exc:
            traceback.print_exc()
            reason = f"{type(exc).__name__}: {exc}"
            show("error", f"The app stopped because of an error:\n{reason}", kept.get())
            return 1
        printed = kept.get()
        if status != 0:
            reason = _last_lines(printed) or "The app gave no text."
            show("error", f"The app stopped with the exit status {status}:\n{reason}", printed)
        elif text_is_result and printed and old_out is None:
            show("info", printed, "")
        return status
    finally:
        sys.stdout, sys.stderr = old_out, old_err


if __name__ == "__main__":
    sys.exit(main())
