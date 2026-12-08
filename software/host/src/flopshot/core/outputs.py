"""The events that the core gives to the user interface (and to the headless runner).

The core calls its listeners in the core thread, and it puts each event on ``Core.events``.
A listener must return quickly. Each event has ``t_ns``, the app time of the event.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from flopshot.storage.model import Labels, MissedRecord, ShotRecord

Level = Literal["info", "warning", "error"]


@dataclass(frozen=True, slots=True)
class LinkStatus:
    t_ns: int
    connected: bool
    ready: bool
    text: str
    hello: dict[str, Any] | None = None


@dataclass(frozen=True, slots=True)
class ControllerRestarted:
    """Design 7.2: the controller restarted. The strobe is not armed; the user must push
    Ready again."""

    t_ns: int
    boot: int  # the start-up number in the session, from 1
    boot_id: int
    text: str


@dataclass(frozen=True, slots=True)
class ArmState:
    """The arm state that the core knows from the controller (``state`` records, restarts)."""

    t_ns: int
    armed: bool
    text: str


@dataclass(frozen=True, slots=True)
class CameraStatus:
    t_ns: int
    camera: str
    connected: bool
    mode: str | None
    text: str


@dataclass(frozen=True, slots=True)
class ShotStarted:
    """The first line of a shot arrived; the record has its number (format 4.1)."""

    t_ns: int
    number: int
    shot_id: int | None


@dataclass(frozen=True, slots=True)
class RecordCompleted:
    """The core completed a record and gave it to the record consumers.

    ``verdict``: "pass"/"fail" for a shot, None for a missed record. ``failed``: the names of
    the checks that failed. ``status``: the ``status`` of a missed record.
    """

    t_ns: int
    number: int
    kind: str
    verdict: str | None
    failed: tuple[str, ...]
    checks: dict[str, Any] | None
    status: str | None
    record: ShotRecord | MissedRecord = field(repr=False)


@dataclass(frozen=True, slots=True)
class RecordWritten:
    t_ns: int
    number: int | None
    kind: str
    ok: bool
    text: str


@dataclass(frozen=True, slots=True)
class DumpProgress:
    """Missed shot: "receiving data" (design 8.1, step 2)."""

    t_ns: int
    number: int
    radar_received: int
    radar_expected: int | None
    det_received: int
    det_expected: int | None
    text: str


@dataclass(frozen=True, slots=True)
class LabelsChanged:
    """The labels of a record changed. ``queued``: the record is still being written; the
    change goes to the disk when the writer has finished."""

    t_ns: int
    number: int
    labels: Labels
    queued: bool
    text: str


@dataclass(frozen=True, slots=True)
class CurrentValues:
    t_ns: int
    club: str | None
    ball: str | None
    player: str | None


@dataclass(frozen=True, slots=True)
class DiskStatusEvent:
    t_ns: int
    free_gb: float
    level: str  # "ok", "low", "critical"
    can_arm: bool
    text: str


@dataclass(frozen=True, slots=True)
class Message:
    """A warning, an error or information for the user, in words."""

    t_ns: int
    level: Level
    source: str
    text: str


@dataclass(frozen=True, slots=True)
class SessionEnded:
    t_ns: int
    folder: str
    counts: dict[str, int]


CoreEvent = (
    LinkStatus
    | ControllerRestarted
    | ArmState
    | CameraStatus
    | ShotStarted
    | RecordCompleted
    | RecordWritten
    | DumpProgress
    | LabelsChanged
    | CurrentValues
    | DiskStatusEvent
    | Message
    | SessionEnded
)
