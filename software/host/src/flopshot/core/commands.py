"""User commands to the core (design sections 8, 9 and 11). The UI or the runner puts them in
the core queue. None of them arms the strobe: milestone 3 has no arm manager."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

Report = Literal["false_trigger", "bad_capture"]
CurrentField = Literal["club", "ball", "player"]


@dataclass(frozen=True, slots=True)
class MissedShot:
    """Key M. ``t_ns``: the app time of the key press (None: when the core gets it)."""

    t_ns: int | None = None


@dataclass(frozen=True, slots=True)
class ToggleReport:
    """Keys F and B: toggle a report on the last record."""

    report: Report


@dataclass(frozen=True, slots=True)
class UndoLabel:
    """Ctrl+Z: undo the last label change of the last record."""


@dataclass(frozen=True, slots=True)
class SetCurrent:
    """Set the current club, ball type or player of the session (for the next records)."""

    field: CurrentField
    value: str | None


@dataclass(frozen=True, slots=True)
class ApplyCurrent:
    """Key L: apply the current club, ball type and player to the last record."""


@dataclass(frozen=True, slots=True)
class SetNote:
    """Key N: the note of the last record."""

    text: str


@dataclass(frozen=True, slots=True)
class ManualTrigger:
    """Ctrl+T: ``trig``. The controller refuses it when it is not in READY."""


@dataclass(frozen=True, slots=True)
class StopController:
    """Esc: ``stop``. Allowed at all times."""


@dataclass(frozen=True, slots=True)
class EndSession:
    """End the session: stop the capture, close the writer, end the session."""

    reason: str = field(default="user")


Command = (
    MissedShot
    | ToggleReport
    | UndoLabel
    | SetCurrent
    | ApplyCurrent
    | SetNote
    | ManualTrigger
    | StopController
    | EndSession
)
