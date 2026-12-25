"""The Qt messages in the log of the app (issue #423): qDebug to qFatal go to the logger ``qt``."""

from __future__ import annotations

import logging
from collections.abc import Callable

from PySide6.QtCore import QMessageLogContext, QtMsgType, qInstallMessageHandler

log = logging.getLogger("qt")

LEVELS = {
    QtMsgType.QtDebugMsg: logging.DEBUG,
    QtMsgType.QtInfoMsg: logging.INFO,
    QtMsgType.QtWarningMsg: logging.WARNING,
    QtMsgType.QtCriticalMsg: logging.ERROR,
    QtMsgType.QtFatalMsg: logging.CRITICAL,  # Qt stops the process after the handler
}


def _to_log(kind: QtMsgType, context: QMessageLogContext, message: str) -> None:
    category = context.category or "default"
    prefix = "" if category == "default" else f"{category}: "
    log.log(LEVELS.get(kind, logging.WARNING), "%s%s", prefix, message)


def install_qt_message_handler() -> Callable[[], None]:
    """Send the Qt messages to the log. Returns the function that restores the earlier handler."""
    earlier = qInstallMessageHandler(_to_log)

    def restore() -> None:
        qInstallMessageHandler(earlier)

    return restore
