"""The path from Esc and the Stop button to ``Stop()`` (design section 11; issue #365).

This is the safety path of the user interface. The main window, the shot browser and the
settings window use these functions, so that the rules are the same in each window:

- ``send_stop`` sends only ``Stop()`` (never an activity before it) and never raises. Each
  result that is not true means that Stop was not sent (no session). An error of the proxy is
  logged and becomes an error result. The window shows the text of the result.
- ``stop_route`` tells what a key event means for the Stop of a window: Esc (with any
  modifier) in the window itself is ``OWN`` (the window sends Stop and takes the key); Esc that
  arrives at a dialog of the window is ``DIALOG`` (the window sends Stop, and the dialog gets
  the key as usual, for example to close). A dialog that sends Stop for Esc itself
  (``SENDS_STOP_ON_ESC``) gets no second one. Only a window without a parent sends Stop for its
  dialogs: with a parent (the main window), the parent does it.
"""

from __future__ import annotations

import enum
import logging
from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import QEvent, QObject
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QWidget

from flopshot.core import commands as cmd
from flopshot.ui.keys import Action, action_for_key

log = logging.getLogger(__name__)

#: The text when the app has no session to send Stop to.
NO_SESSION_STOP_TEXT = "No session: the app cannot send stop."
#: The text when Stop went to the core.
STOP_SENT_TEXT = "Stop sent."


@dataclass(frozen=True, slots=True)
class StopResult:
    """The result of ``send_stop``: ``sent``, and the level (``info``, ``warning`` or
    ``error``, as ``style.LEVEL_COLOURS``) and the text for the user."""

    sent: bool
    level: str
    text: str


def send_stop(proxy: Any) -> StopResult:
    """Give ``Stop()`` to the proxy. Never raises: Esc and the Stop button must always operate,
    also after an error elsewhere."""
    try:
        sent = proxy.command(cmd.Stop())
    except Exception as exc:
        log.exception("Stop")
        return StopResult(False, "error", f"Stop was not sent: {exc}")
    if not sent:  # AppProxy gives False without a session; each result that is not true
        return StopResult(False, "warning", NO_SESSION_STOP_TEXT)
    return StopResult(True, "info", STOP_SENT_TEXT)


def is_stop_key(event: QEvent) -> bool:
    """True for a key press of the Stop key (Esc, with any modifier; keys.py)."""
    if event.type() != QEvent.Type.KeyPress or not isinstance(event, QKeyEvent):
        return False
    key_action = action_for_key(event.key(), event.modifiers())
    return key_action is not None and key_action.action is Action.STOP


def is_child_window(owner: QWidget, window: QWidget) -> bool:
    """True if ``owner`` is a parent (at any level) of ``window``."""
    parent = window.parentWidget()
    while parent is not None:
        if parent is owner:
            return True
        parent = parent.parentWidget()
    return False


class StopRoute(enum.Enum):
    """What a key event means for the Stop of a window (``stop_route``)."""

    NOT_STOP = "not_stop"  # not the Stop key, or not a widget
    OWN = "own"  # Esc in the window: send Stop, take the key
    DIALOG = "dialog"  # Esc at a dialog of the window: send Stop, the dialog gets the key
    OTHER = "other"  # Esc for another window: do nothing


def stop_route(owner: QWidget, obj: QObject, event: QEvent) -> StopRoute:
    """The route of a key event that an application event filter of ``owner`` sees."""
    if not isinstance(obj, QWidget) or not is_stop_key(event):
        return StopRoute.NOT_STOP
    window = obj.window()
    if window is owner:
        return StopRoute.OWN
    if (
        owner.parentWidget() is None  # with a parent, the parent window does this
        and obj is window
        and is_child_window(owner, window)
        and not getattr(window, "SENDS_STOP_ON_ESC", False)
    ):
        return StopRoute.DIALOG
    return StopRoute.OTHER
