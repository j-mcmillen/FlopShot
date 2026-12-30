"""The keys of the main window (design section 11) and the commands of each action.

``action_for_key`` turns a key into an action. ``ActionMapper`` turns an action into the
commands for the core. Each action of a key or a button sends ``UserActivity()`` first
(contract section 2), with two exceptions. Stop sends only ``Stop()``: a user extension before
``stop`` would delay the stop, and after ``stop`` it could arm again. The keys that change the page
send nothing.

With firmware 0.7.0 or later (protocol 5, issue #50), the core extends the arm time for
``UserActivity()`` while the app's normal arm runs. With older firmware, the core ignores it for
the arm: only R and the Ready button (``Ready()``) extend. ``UserActivity()`` never arms.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import Enum, auto
from typing import Any

from PySide6.QtCore import Qt

from flopshot.core import commands as cmd
from flopshot.storage.model import BALL_TYPES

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
# BALL_TYPES (the ball types, in the order of the lists and of key T) comes from the storage
# model (shot record format, section 5.2). The UI imports it from here.


class Action(Enum):
    READY = auto()
    STOP = auto()
    MISSED = auto()
    FALSE_TRIGGER = auto()
    BAD_CAPTURE = auto()
    UNDO = auto()
    CLUB_NEXT = auto()
    CLUB_PREVIOUS = auto()
    BALL_TOGGLE = auto()  # key T: the next ball type of BALL_TYPES
    PLAYER_NEXT = auto()
    APPLY = auto()
    NOTE = auto()
    MANUAL_TRIGGER = auto()
    CLUB_SLOT = auto()  # with a slot number 0 to 9
    REFERENCE = auto()  # key D: open the reference panel (capture mode, issue #140)
    NO_READING = auto()  # Ctrl+D: the reference device did not read the last shot
    PAGE_PLAY = auto()  # Ctrl+1: show the page Play (no command)
    PAGE_SETUP = auto()  # Ctrl+2: show the page Setup (no command)
    PAGE_SETTINGS = auto()  # Ctrl+3: show the page Settings (no command)


#: The actions that change only the view: they send no command, also no user activity.
VIEW_ACTIONS = frozenset({Action.PAGE_PLAY, Action.PAGE_SETUP, Action.PAGE_SETTINGS})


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
    Qt.Key.Key_D.value: Action.REFERENCE,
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
        if key == Qt.Key.Key_D.value:
            return KeyAction(Action.NO_READING)
        if key == Qt.Key.Key_1.value:
            return KeyAction(Action.PAGE_PLAY)
        if key == Qt.Key.Key_2.value:
            return KeyAction(Action.PAGE_SETUP)
        if key == Qt.Key.Key_3.value:
            return KeyAction(Action.PAGE_SETTINGS)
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
        if action in VIEW_ACTIONS:
            return []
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
            # The next ball type, in the order of BALL_TYPES; after the last, the first.
            # A current ball type that is not known (None) gives the first ("normal").
            ball = _next(BALL_TYPES, self.current["ball"], 1)
            if ball is not None:
                out.append(cmd.SetCurrent("ball", ball))
        elif action is Action.PLAYER_NEXT:
            player = _next(self.players, self.current["player"], 1)
            if player is not None:
                out.append(cmd.SetCurrent("player", player))
        # Action.NOTE, REFERENCE and NO_READING: only the activity. The window opens the note
        # field or the reference panel, or sends EnterReference with the record number.
        return out


# ---------------------------------------------------------------- labelling view (V9-T2)
# The keys of the labelling view of the shot browser (design section 10.2, "Labels" tab).
# They operate only when the image of the labelling view has the keyboard focus. Esc stays
# Stop (``action_for_key``): the browser window takes Esc before the view.


class LabelAction(Enum):
    NEXT_FRAME = auto()
    PREVIOUS_FRAME = auto()
    NEXT_ITEM = auto()
    PREVIOUS_ITEM = auto()
    CONFIRM = auto()  # confirm the selected item (or write its change)
    REMOVE = auto()
    COMPLETE = auto()  # complete the frame for ball and club, then the next frame
    COMPLETE_BALL = auto()  # complete the frame for ball only, then the next frame
    UNDO = auto()  # a second undo is the redo (format section 5.9.7)
    MOVE = auto()  # dx, dy: move the selected item (pixels)
    MOVE_POINT = auto()  # dx, dy: move the club point only
    SIZE = auto()  # step: radius of a ball, or each edge of a club box (pixels)
    FLASH = auto()  # value: the flash of the selected item, None for "not known"
    AT_REST = auto()
    PARTIAL = auto()
    ADD_BALL = auto()  # a mouse drag on the image makes a ball circle
    ADD_CLUB = auto()  # a mouse drag on the image makes a club box
    TAG = auto()  # tag: the name of the image tag
    FINDER = auto()  # run the first detector on the frame (V9-T3)
    NEXT_REVIEW = auto()  # the next frame of the review queue (V9-T4)
    FIT = auto()
    HELP = auto()


@dataclass(frozen=True, slots=True)
class LabelKey:
    action: LabelAction
    dx: float = 0.0
    dy: float = 0.0
    step: float = 0.0
    value: int | None = None
    tag: str = ""


#: The tag keys: one key for each standard tag (format section 5.9.8).
TAG_KEYS: dict[int, str] = {
    Qt.Key.Key_G.value: "glare",
    Qt.Key.Key_O.value: "club_covers_ball",
    Qt.Key.Key_V.value: "balls_overlap",
    Qt.Key.Key_E.value: "ball_at_edge",
    Qt.Key.Key_L.value: "player_visible",
    Qt.Key.Key_D.value: "dark",
    Qt.Key.Key_U.value: "not_usable",
}
#: One arrow key moves the item by this distance (pixels of the image); with Shift, by
#: ``MOVE_STEP_LARGE``.
MOVE_STEP = 1.0
MOVE_STEP_LARGE = 10.0
#: One size key changes the radius (or each box edge) by this distance; with Shift, by
#: ``SIZE_STEP_LARGE``.
SIZE_STEP = 0.5
SIZE_STEP_LARGE = 5.0

_ARROWS = {
    Qt.Key.Key_Left.value: (-1.0, 0.0),
    Qt.Key.Key_Right.value: (1.0, 0.0),
    Qt.Key.Key_Up.value: (0.0, -1.0),
    Qt.Key.Key_Down.value: (0.0, 1.0),
}
_SIZE_UP = (
    Qt.Key.Key_BracketRight.value,
    Qt.Key.Key_BraceRight.value,
    Qt.Key.Key_Plus.value,
    Qt.Key.Key_Equal.value,
)
_SIZE_DOWN = (
    Qt.Key.Key_BracketLeft.value,
    Qt.Key.Key_BraceLeft.value,
    Qt.Key.Key_Minus.value,
    Qt.Key.Key_Underscore.value,
)
_LABEL_PLAIN = {
    Qt.Key.Key_PageDown.value: LabelAction.NEXT_FRAME,
    Qt.Key.Key_Period.value: LabelAction.NEXT_FRAME,
    Qt.Key.Key_PageUp.value: LabelAction.PREVIOUS_FRAME,
    Qt.Key.Key_Comma.value: LabelAction.PREVIOUS_FRAME,
    Qt.Key.Key_Tab.value: LabelAction.NEXT_ITEM,
    Qt.Key.Key_Backtab.value: LabelAction.PREVIOUS_ITEM,
    Qt.Key.Key_Space.value: LabelAction.CONFIRM,
    Qt.Key.Key_Delete.value: LabelAction.REMOVE,
    Qt.Key.Key_Backspace.value: LabelAction.REMOVE,
    Qt.Key.Key_X.value: LabelAction.REMOVE,
    Qt.Key.Key_A.value: LabelAction.AT_REST,
    Qt.Key.Key_P.value: LabelAction.PARTIAL,
    Qt.Key.Key_B.value: LabelAction.ADD_BALL,
    Qt.Key.Key_K.value: LabelAction.ADD_CLUB,
    Qt.Key.Key_F.value: LabelAction.FIT,
    Qt.Key.Key_R.value: LabelAction.FINDER,
    Qt.Key.Key_N.value: LabelAction.NEXT_REVIEW,
    Qt.Key.Key_H.value: LabelAction.HELP,
    Qt.Key.Key_Question.value: LabelAction.HELP,
}
_ENTER = (Qt.Key.Key_Return.value, Qt.Key.Key_Enter.value)

#: The short key help of the labelling view.
LABEL_KEY_HELP: tuple[tuple[str, str], ...] = (
    ("Enter", "complete the frame (ball and club), next frame"),
    ("Shift+Enter", "complete the frame for ball only, next frame"),
    ("PgDn / .", "next frame (at the last frame: next record)"),
    ("PgUp / ,", "previous frame"),
    ("Tab / Shift+Tab", "select the next / previous item"),
    ("Space", "confirm the selected item (or write its change)"),
    ("Del / X", "remove the selected item (the object is not there)"),
    ("Arrows", "move the item 1 px (Shift: 10 px)"),
    ("Ctrl+Arrows", "move the club point only"),
    ("[ ]  - +", "smaller / larger (Shift: 5 px)"),
    ("0 to 9", "the flash of the item; ` (back quote): not known"),
    ("A / P", "at rest (ball) / partial: yes or no"),
    ("B / K", "a mouse drag adds a ball circle / a club box"),
    (
        "G O V E L D U",
        "tags: glare, club covers ball, balls overlap, ball at edge,"
        " player visible, dark, not usable",
    ),
    ("R", "finder labels: the detector on this frame"),
    ("N", "the next frame of the review queue"),
    ("Ctrl+Z", "undo the last change of a person (again: redo)"),
    ("F", "fit the image (wheel: zoom, right drag: pan)"),
    ("Esc", "Stop (as in all windows)"),
)


def label_action_for_key(
    key: int, modifiers: Any = Qt.KeyboardModifier.NoModifier
) -> LabelKey | None:
    """The action of a key in the labelling view, or None. Esc is not here: it is Stop
    (``action_for_key``) in each window."""
    key = int(key.value if isinstance(key, Qt.Key) else key)
    ctrl = _flag(modifiers, Qt.KeyboardModifier.ControlModifier)
    shift = _flag(modifiers, Qt.KeyboardModifier.ShiftModifier)
    alt = _flag(modifiers, Qt.KeyboardModifier.AltModifier)
    meta = _flag(modifiers, Qt.KeyboardModifier.MetaModifier)
    if alt or meta or key == Qt.Key.Key_Escape.value:
        return None
    if key in _ARROWS:
        dx, dy = _ARROWS[key]
        step = MOVE_STEP_LARGE if shift else MOVE_STEP
        action = LabelAction.MOVE_POINT if ctrl else LabelAction.MOVE
        return LabelKey(action, dx=dx * step, dy=dy * step)
    if ctrl:
        if key == Qt.Key.Key_Z.value:
            return LabelKey(LabelAction.UNDO)  # Ctrl+Shift+Z too: the same command (redo)
        return None
    if key in _ENTER:
        return LabelKey(LabelAction.COMPLETE_BALL if shift else LabelAction.COMPLETE)
    if key in _SIZE_UP or key in _SIZE_DOWN:
        big = shift or key in (Qt.Key.Key_BraceRight.value, Qt.Key.Key_BraceLeft.value)
        step = SIZE_STEP_LARGE if big else SIZE_STEP
        return LabelKey(LabelAction.SIZE, step=step if key in _SIZE_UP else -step)
    if key == Qt.Key.Key_Backtab.value or (key == Qt.Key.Key_Tab.value and shift):
        return LabelKey(LabelAction.PREVIOUS_ITEM)
    if key in _DIGITS and not shift:
        return LabelKey(LabelAction.FLASH, value=_DIGITS[key])
    if key in (Qt.Key.Key_QuoteLeft.value, Qt.Key.Key_AsciiTilde.value):
        return LabelKey(LabelAction.FLASH, value=None)
    if key == Qt.Key.Key_Question.value:
        return LabelKey(LabelAction.HELP)
    if shift:
        return None
    if key in TAG_KEYS:
        return LabelKey(LabelAction.TAG, tag=TAG_KEYS[key])
    action = _LABEL_PLAIN.get(key)
    return None if action is None else LabelKey(action)
