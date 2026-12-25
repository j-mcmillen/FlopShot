"""The Qt messages and the errors of Qt slots and event handlers in the log file (issue #423)."""

from __future__ import annotations

import logging
import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from PySide6.QtCore import (
    QCoreApplication,
    QEvent,
    QObject,
    QTimer,
    qCritical,
    qDebug,
    qInstallMessageHandler,
    qWarning,
)
from ui_rig import process_events, qapp

from flopshot import applog
from flopshot.ui.qtlog import install_qt_message_handler

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")


@pytest.fixture
def log(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[applog.AppLog]:
    # The earlier hooks print the error; here they are silent.
    monkeypatch.setattr(sys, "excepthook", lambda *args: None)
    run = applog.setup(tmp_path / "logs", "debug", console=False)
    yield run
    run.close()


def test_the_qt_messages_are_in_the_file_with_their_level(log: applog.AppLog) -> None:
    got: list[str] = []
    before = qInstallMessageHandler(lambda kind, context, text: got.append(text))
    try:
        restore = install_qt_message_handler()
        qDebug("message-1")
        qWarning("message-2 100 %s")
        qCritical("message-3")
        assert got == []
        restore()
        qWarning("message-4")
        assert got == ["message-4"]  # the earlier handler is back
    finally:
        qInstallMessageHandler(before)
    text = log.path.read_text(encoding="utf-8")
    assert "DEBUG MainThread qt: message-1" in text
    assert "WARNING MainThread qt: message-2 100 %s" in text
    assert "ERROR MainThread qt: message-3" in text
    assert "message-4" not in text


def test_an_error_in_a_slot_and_in_an_event_handler_is_in_the_file(log: applog.AppLog) -> None:
    """PySide6 calls ``sys.excepthook`` for an error in a slot or in an event handler that the
    event loop calls. The event loop continues."""
    qapp()

    class Receiver(QObject):
        def event(self, event: QEvent) -> bool:
            if event.type() == QEvent.Type.User:
                raise ValueError("error in the event handler")
            return super().event(event)

    def slot() -> None:
        raise RuntimeError("error in the slot")

    receiver = Receiver()
    timer = QTimer()
    timer.setSingleShot(True)
    timer.timeout.connect(slot)
    timer.start(0)
    QCoreApplication.postEvent(receiver, QEvent(QEvent.Type.User))
    for _ in range(20):
        process_events()
        if not timer.isActive():
            break
    text = log.path.read_text(encoding="utf-8")
    assert text.count("CRITICAL MainThread flopshot.unexpected") == 2
    assert "RuntimeError: error in the slot" in text
    assert "error in the event handler" in text
    assert "in slot" in text  # the traceback names the function
    logging.getLogger("flopshot").info("the app continues")
    assert "the app continues" in log.path.read_text(encoding="utf-8")


def test_a_fatal_qt_message_is_in_the_file(tmp_path: Path) -> None:
    code = (
        "import sys; from pathlib import Path; from PySide6.QtCore import qFatal; "
        "from flopshot import applog; from flopshot.ui import qtlog; "
        "applog.setup(Path(sys.argv[1]), console=False); qtlog.install_qt_message_handler(); "
        "qFatal('the end')"
    )
    env = dict(os.environ, PYTHONPATH=str(Path(applog.__file__).parents[1]))
    done = subprocess.run(
        [sys.executable, "-c", code, str(tmp_path)], env=env, capture_output=True, timeout=60
    )
    assert done.returncode != 0
    (files,) = applog.run_files(tmp_path)
    text = files[0].read_text(encoding="utf-8")
    # PySide6 gives the text of a qFatal() of Python code first, then the fatal message.
    assert "MainThread qt: the end" in text and "CRITICAL MainThread qt: " in text
