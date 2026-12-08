"""The keys of the main window (design section 11) and the commands of each action.

``action_for_key`` turns a key into an action. ``ActionMapper`` turns an action into the
commands for the core. Each action of a key or a button sends ``UserActivity()`` first
(contract section 2), with one exception: Stop sends only ``Stop()``. A user extension
before ``stop`` would delay the stop, and after ``stop`` it could arm again.

Owner decision (milestone 4 fixes): until firmware issue #50 (a command that only extends),
the core ignores ``UserActivity()`` for the arm. Only R and the Ready button (``Ready()``)
extend the arm time. The UI still sends ``UserActivity()`` (the contract is unchanged).
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import Enum, auto
from typing import Any

from PySide6.QtCore import Qt

from flopshot.core import commands as cmd

DEFAULT_CLUBS: tuple[str, ...] = (
    "Dr",
    "3w",
    "5w",
    "4h",
    "4i",
    "5i",
    "6i",
    "7i",
    "8i",
    "9i",
    "PW",
    "GW",
    "SW",
    "LW",
    "Putter",
)
BALL_TYPES: tuple[str, ...] = ("normal", "radar")


class Action(Enum):
    READY = auto()
    STOP = auto()
    MISSED = auto()
    FALSE_TRIGGER = auto()
    BAD_CAPTURE = auto()
    UNDO = auto()
    CLUB_NEXT = auto()
    CLUB_PREVIOUS = auto()
    BALL_TOGGLE = auto()
    PLAYER_NEXT = auto()
    APPLY = auto()
    NOTE = auto()
    MANUAL_TRIGGER = auto()
    CLUB_SLOT = auto()  # with a slot number 0 to 9


@dataclass(frozen=True, slots=True)
class KeyAction:
    action: Action
    slot: int | None = None  # CLUB_SLOT: index in the club list (key 1 = 0, key 0 = 9)


_DIGITS = {getattr(Qt.Key, f"Key_{d}").value: d for d in range(10)}
_PLAIN = {
    Qt.Key.Key_R.value: Action.READY,
    Qt.Key.Key_M.value: Action.MISSED,
    Qt.Key.Key_F.value: Action.FALSE_TRIGGER,
    Qt.Key.Key_B.value: Action.BAD_CAPTURE,
    Qt.Key.Key_T.value: Action.BALL_TOGGLE,
    Qt.Key.Key_P.value: Action.PLAYER_NEXT,
    Qt.Key.Key_L.value: Action.APPLY,
    Qt.Key.Key_N.value: Action.NOTE,
}


def _flag(modifiers: Any, flag: Qt.KeyboardModifier) -> bool:
    return bool(Qt.KeyboardModifier(modifiers) & flag) if modifiers is not None else False


def action_for_key(key: int, modifiers: Any = Qt.KeyboardModifier.NoModifier) -> KeyAction | None:
    """The action of a key (design section 11), or None. The keypad digits count as digits."""
    key = int(key.value if isinstance(key, Qt.Key) else key)
    ctrl = _flag(modifiers, Qt.KeyboardModifier.ControlModifier)
    shift = _flag(modifiers, Qt.KeyboardModifier.ShiftModifier)
    alt = _flag(modifiers, Qt.KeyboardModifier.AltModifier)
    meta = _flag(modifiers, Qt.KeyboardModifier.MetaModifier)
    if key == Qt.Key.Key_Escape.value:
        return KeyAction(Action.STOP)  # with any modifier
    if alt or meta:
        return None
    if ctrl:
        if shift:
            return None
        if key == Qt.Key.Key_Z.value:
            return KeyAction(Action.UNDO)
        if key == Qt.Key.Key_T.value:
            return KeyAction(Action.MANUAL_TRIGGER)
        return None
    if key == Qt.Key.Key_C.value:
        return KeyAction(Action.CLUB_PREVIOUS if shift else Action.CLUB_NEXT)
    if shift:
        return None
    if key in _DIGITS:
        digit = _DIGITS[key]
        return KeyAction(Action.CLUB_SLOT, 9 if digit == 0 else digit - 1)
    action = _PLAIN.get(key)
    return None if action is None else KeyAction(action)


def _next(items: Sequence[str], current: str | None, step: int) -> str | None:
    if not items:
        return None
    if current not in items:
        return items[0] if step > 0 else items[-1]
    return items[(list(items).index(current) + step) % len(items)]


class ActionMapper:
    """The commands of each action, from the club list, the players and the current values.

    ``current`` holds the current club, ball and player as the core last reported them
    (``CurrentValues``); the mapper does not change them itself.
    """

    def __init__(
        self,
        now_ns: Callable[[], int],
        clubs: Sequence[str] = DEFAULT_CLUBS,
        players: Sequence[str] = (),
    ) -> None:
        self._now_ns = now_ns
        self.clubs: list[str] = list(clubs)
        self.players: list[str] = list(players)
        self.current: dict[str, str | None] = {"club": None, "ball": None, "player": None}

    def commands_for(self, key_action: KeyAction) -> list[Any]:
        """The commands for the core, in order. An empty list: nothing to send."""
        action = key_action.action
        if action is Action.STOP:
            return [cmd.Stop()]
        out: list[Any] = [cmd.UserActivity()]
        if action is Action.READY:
            out.append(cmd.Ready())
        elif action is Action.MISSED:
            out.append(cmd.MissedShot(self._now_ns()))
        elif action is Action.FALSE_TRIGGER:
            out.append(cmd.ToggleReport("false_trigger"))
        elif action is Action.BAD_CAPTURE:
            out.append(cmd.ToggleReport("bad_capture"))
        elif action is Action.UNDO:
            out.append(cmd.UndoLabel())
        elif action is Action.APPLY:
            out.append(cmd.ApplyCurrent())
        elif action is Action.MANUAL_TRIGGER:
            out.append(cmd.ManualTrigger())
        elif action is Action.CLUB_SLOT:
            slot = key_action.slot if key_action.slot is not None else -1
            if 0 <= slot < min(10, len(self.clubs)):
                out.append(cmd.SetCurrent("club", self.clubs[slot]))
        elif action in (Action.CLUB_NEXT, Action.CLUB_PREVIOUS):
            step = 1 if action is Action.CLUB_NEXT else -1
            club = _next(self.clubs, self.current["club"], step)
            if club is not None:
                out.append(cmd.SetCurrent("club", club))
        elif action is Action.BALL_TOGGLE:
            ball = "radar" if self.current["ball"] == "normal" else "normal"
            out.append(cmd.SetCurrent("ball", ball))
        elif action is Action.PLAYER_NEXT:
            player = _next(self.players, self.current["player"], 1)
            if player is not None:
                out.append(cmd.SetCurrent("player", player))
        # Action.NOTE: only the activity; the window opens the note field.
        return out
