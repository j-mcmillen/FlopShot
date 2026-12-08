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


#: The values of ``ArmState.state``.
ArmStateName = Literal["idle", "armed", "bench", "stopped", "fault"]


@dataclass(frozen=True, slots=True)
class ArmState:
    """The arm state from the arm manager (design 9). The controller records and acks decide
    it; the app never guesses an arm that the controller did not report.

    ``armed``: the controller reported an arm (normal or bench) and no disarm since. It stays
    True when the link is lost: the firmware disarms by itself at ``arm_end_ns``.
    ``state``: "idle" (not armed), "armed" (normal arm), "bench" (bench arm), "stopped" (the
    app sent ``stop``; the controller did not confirm it yet), "fault" (a fault window that the
    user did not close: no arm until ``AcknowledgeFault``).
    ``arm_end_ns``: app clock time when the arm time ends (the UI counts down by itself).
    ``auto_end_ns``: app clock time when the automatic extensions stop (last user extension +
    ``auto_limit_s``), for an arm that the app started; else None.
    ``can_arm``: the Ready key would arm (in IDLE) or extend (while armed). ``reason``: why
    not, in words (empty when ``can_arm``).
    ``arm_time_s``: the arm time setting of the app (``SetArmTime``, 10 s to 600 s), for the
    settings window. None only from code that does not know it.
    ``unconfirmed``: the app assumes this state; the controller did not confirm it. True after
    an arm command without an answer (the arm is "possibly done") and while a ``stop`` is not
    confirmed. ``armed`` stays True then: the UI never shows "not armed" for it.
    """

    t_ns: int
    armed: bool
    text: str
    state: str = "idle"
    arm_end_ns: int | None = None
    auto_end_ns: int | None = None
    can_arm: bool = False
    reason: str = ""
    arm_time_s: int | None = None
    unconfirmed: bool = False


@dataclass(frozen=True, slots=True)
class FaultRaised:
    """Show the red fault window over the main window (design 9). Once for each fault.

    ``power_off``: the firmware text tells the user to disconnect the power supply (or that a
    failure possibly keeps the emitters on): show that instruction first.
    """

    t_ns: int
    text: str
    power_off: bool


@dataclass(frozen=True, slots=True)
class FaultCleared:
    """After ``AcknowledgeFault``: the fault window can close; the arm is possible again."""

    t_ns: int


@dataclass(frozen=True, slots=True)
class ControllerSettings:
    """The answer of ``get`` (controller link 7.3): the settings and their ranges.

    ``ranges``: for each setting ``{"min": a, "max": b}`` (numbers) or ``{"values": [...]}``
    (the permitted values), from the ``[minimum, maximum]`` or the list of the firmware.
    ``text``: the firmware answer of the last ``set`` (empty after ``ReadSettings``).
    """

    t_ns: int
    values: dict[str, object]
    ranges: dict[str, dict]
    text: str


@dataclass(frozen=True, slots=True)
class SessionCountsEvent:
    """The session row of design 10.1, after each record and each report change.

    ``passes_in_a_row``: shot records with the verdict "pass" since the last other shot.
    ``radar_start_percent``: shots with the trigger "radar" / shots with a controller record
    x 100 (None: no such shot). ``false_trigger_count``: records with the false-trigger report.
    """

    t_ns: int
    passes_in_a_row: int
    radar_start_percent: float | None
    false_trigger_count: int
    shots: int
    missed: int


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
    | FaultRaised
    | FaultCleared
    | ControllerSettings
    | SessionCountsEvent
)
