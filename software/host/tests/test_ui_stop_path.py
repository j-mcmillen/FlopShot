"""The one Stop path of the windows (ui/stop_path.py, issue #365). Qt runs offscreen."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import logging
from collections.abc import Iterator
from typing import Any

import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication, QDialog, QLineEdit, QWidget

from flopshot.core import commands as cmd
from flopshot.ui import style
from flopshot.ui.stop_path import (
    NO_SESSION_STOP_TEXT,
    STOP_SENT_TEXT,
    StopRoute,
    is_child_window,
    is_stop_key,
    send_stop,
    stop_route,
)

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")


class Proxy:
    def __init__(self, result: Any = True, error: Exception | None = None) -> None:
        self.result = result
        self.error = error
        self.commands: list[Any] = []

    def command(self, command: Any) -> Any:
        self.commands.append(command)
        if self.error is not None:
            raise self.error
        return self.result


def key(k: Qt.Key, modifiers: Qt.KeyboardModifier = Qt.KeyboardModifier.NoModifier) -> QKeyEvent:
    return QKeyEvent(QEvent.Type.KeyPress, k, modifiers)


@pytest.fixture
def windows() -> Iterator[tuple[QWidget, QLineEdit, QDialog, QLineEdit]]:
    """A window without a parent with a field, and a dialog of it with a field."""
    app = QApplication.instance() or QApplication([])
    assert app is not None
    owner = QWidget()
    field = QLineEdit(owner)
    dialog = QDialog(owner)
    dialog_field = QLineEdit(dialog)
    yield owner, field, dialog, dialog_field
    owner.deleteLater()


def test_send_stop_sends_only_stop_and_reads_each_false_result_as_not_sent() -> None:
    proxy = Proxy(True)
    result = send_stop(proxy)
    assert proxy.commands == [cmd.Stop()]
    assert result.sent and result.level == "info" and result.text == STOP_SENT_TEXT
    for value in (False, None, 0):
        result = send_stop(Proxy(value))
        assert not result.sent and result.level == "warning"
        assert result.text == NO_SESSION_STOP_TEXT


def test_send_stop_never_raises_and_logs_the_error(caplog: pytest.LogCaptureFixture) -> None:
    proxy = Proxy(error=ValueError("broken core"))
    with caplog.at_level(logging.ERROR):
        result = send_stop(proxy)
    assert proxy.commands == [cmd.Stop()]
    assert not result.sent and result.level == "error"
    assert result.text == "Stop was not sent: broken core"
    assert result.level in style.LEVEL_COLOURS
    assert any("Stop" in r.getMessage() for r in caplog.records)


def test_the_stop_key_is_esc_with_any_modifier() -> None:
    assert is_stop_key(key(Qt.Key.Key_Escape))
    assert is_stop_key(key(Qt.Key.Key_Escape, Qt.KeyboardModifier.ShiftModifier))
    assert is_stop_key(key(Qt.Key.Key_Escape, Qt.KeyboardModifier.ControlModifier))
    assert not is_stop_key(key(Qt.Key.Key_R))
    release = QKeyEvent(QEvent.Type.KeyRelease, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier)
    assert not is_stop_key(release)
    assert not is_stop_key(QEvent(QEvent.Type.FocusIn))


def test_the_route_of_esc(windows: tuple[QWidget, QLineEdit, QDialog, QLineEdit]) -> None:
    owner, field, dialog, dialog_field = windows
    esc = key(Qt.Key.Key_Escape)
    # In the window: also in its field.
    assert stop_route(owner, owner, esc) is StopRoute.OWN
    assert stop_route(owner, field, esc) is StopRoute.OWN
    assert stop_route(owner, field, key(Qt.Key.Key_R)) is StopRoute.NOT_STOP
    # A dialog of the window: only at the dialog itself (one Stop for one key).
    assert is_child_window(owner, dialog)
    assert stop_route(owner, dialog, esc) is StopRoute.DIALOG
    assert stop_route(owner, dialog_field, esc) is StopRoute.OTHER
    # A dialog that sends Stop itself gets no second one.
    dialog.SENDS_STOP_ON_ESC = True  # type: ignore[attr-defined]
    assert stop_route(owner, dialog, esc) is StopRoute.OTHER
    # Another window.
    other = QWidget()
    try:
        assert not is_child_window(owner, other)
        assert stop_route(owner, other, esc) is StopRoute.OTHER
    finally:
        other.deleteLater()


def test_a_window_with_a_parent_leaves_its_dialogs_to_the_parent() -> None:
    app = QApplication.instance() or QApplication([])
    assert app is not None
    top = QWidget()
    try:
        owner = QDialog(top)
        dialog = QDialog(owner)
        assert stop_route(owner, owner, key(Qt.Key.Key_Escape)) is StopRoute.OWN
        assert stop_route(owner, dialog, key(Qt.Key.Key_Escape)) is StopRoute.OTHER
        assert stop_route(top, dialog, key(Qt.Key.Key_Escape)) is StopRoute.DIALOG
    finally:
        top.deleteLater()
