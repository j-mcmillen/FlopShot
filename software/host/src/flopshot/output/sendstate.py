"""The state objects that the OpenGolfSim output gives to the core and to the user interface
(issue #425, docs/opengolfsim-output.md, sections 10 to 13).

This module is the contract of issue #425. It has only data types and pure functions: no
socket, no thread, no file, no Qt. The bridge (``flopshot.output.integration``) makes the
objects. The core copies them into ``OpenGolfSimStatus`` and into ``events.jsonl``. The user
interface only reads them.

- ``LinkState``: the state of the connection to OpenGolfSim, for the badge of the main window.
- ``RecordSend``: the send state of one shot record ("sent", "not sent: reason").
- ``SendAgain``: whether the user can send a record again, and whether a question comes first.
- ``SendEvent``: one finished send attempt, for the event ``opengolfsim_send`` of
  ``events.jsonl`` (shot record format, section 6.2).
- ``DeviceInputs``, ``DeviceDecision``: the inputs and the result of the rule of the device
  status (``flopshot.output.device_status``).
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from flopshot.output.opengolfsim import OpenGolfSimShot, SendKind, SendResult

__all__ = [
    "KIND_REFUSED_BY_RULE",
    "MAX_RECORD_SENDS",
    "OUTCOME_NOT_SENT",
    "OUTCOME_SENT",
    "REASON_PLAYED",
    "SEND_EVENT_TYPE",
    "DeviceDecision",
    "DeviceInputs",
    "LinkState",
    "RecordSend",
    "RecordSendState",
    "SendAgain",
    "SendEvent",
    "result_kind",
    "send_again_rule",
]

#: The ``type`` of the event of one send in ``events.jsonl``.
SEND_EVENT_TYPE = "opengolfsim_send"

#: ``SendEvent.outcome``.
OUTCOME_SENT = "sent"
OUTCOME_NOT_SENT = "not_sent"
#: ``SendEvent.kind`` when the gate or the rule of the values refused the record.
KIND_REFUSED_BY_RULE = "refused_by_rule"

#: The largest number of ``RecordSend`` objects in ``OpenGolfSimSnapshot.sends`` (the newest
#: records). The history of the main window does not show more records.
MAX_RECORD_SENDS = 32

#: The reason of a record of a played (synthetic) session that the output holds back.
REASON_PLAYED = "played session (synthetic shots): not sent without the permission of the user"


class LinkState(StrEnum):
    """The state of the connection to OpenGolfSim (the badge of the main window)."""

    OFF = "off"
    """The output is off (also: no session, the output is closed)."""
    CONNECTING = "connecting"
    """The output is on and no connection attempt has a result yet. In per-shot mode: the
    output is on and no shot was sent yet."""
    CONNECTED = "connected"
    """The connection is there. In per-shot mode: the last send had a connection."""
    DISCONNECTED = "disconnected"
    """The connection is lost or an attempt failed; the output tries again (persistent mode).
    In per-shot mode: the last send had no connection."""


class RecordSendState(StrEnum):
    """The send state of one shot record."""

    PENDING = "pending"
    """The shot is in the queue of the output or on its way: no outcome yet."""
    SENT = "sent"
    """The shot line went out and OpenGolfSim did not refuse it (``SendKind.SENT``)."""
    NOT_SENT = "not_sent"
    """Each other outcome: the gate or the rule of the values refused the record, or the
    send did not end as ``sent``. ``RecordSend.kind`` and ``reason`` tell which."""


class SendAgain(StrEnum):
    """Whether the action "Send the last shot again" can send a record."""

    NO = "no"
    """Not possible now: the shot has no outcome yet, or the record can never be sent (a
    missed-shot record, an incomplete controller record), or it has the label "false trigger"
    or "bad capture" now."""
    FREE = "free"
    """Possible without a question: OpenGolfSim does not have the shot."""
    CONFIRM = "confirm"
    """Possible only after a question to the user: OpenGolfSim has the shot or possibly has
    it (sent, sent without acknowledgement, a fault after the write). A second send can give
    the shot two times in OpenGolfSim."""


def send_again_rule(state: RecordSendState, kind: SendKind | None, answer: str = "") -> SendAgain:
    """The rule of ``RecordSend.again`` from the state and the kind of the last attempt.

    - no outcome yet: ``NO``;
    - sent (with or without the acknowledgement) and ``SendKind.FAILED`` (the shot is
      possibly in OpenGolfSim): ``CONFIRM``;
    - not sent with no ``SendKind`` (the gate or the rule of the values refused the record),
      ``REFUSED`` (OpenGolfSim refused it), ``NOT_SENT``, ``CLOSED``, ``DROPPED``: ``FREE``.

    The bridge sets ``NO`` by itself for a record that can never be sent. ``answer`` is not
    used by the rule now (the question text of the user interface uses it)."""
    del answer
    if state is RecordSendState.PENDING:
        return SendAgain.NO
    if state is RecordSendState.SENT or kind is SendKind.FAILED:
        return SendAgain.CONFIRM
    return SendAgain.FREE


@dataclass(frozen=True, slots=True)
class RecordSend:
    """The send state of one shot record, after its last attempt.

    ``record``: the record number. ``attempt``: 1 for the first attempt, 2 and more for
    "send again". ``state``: see ``RecordSendState``. ``kind``: the ``SendKind`` of the
    ``SendResult``; None when no shot was given to the output (the gate or the rule of the
    values refused the record) and while the state is ``PENDING``. ``reason``: why the shot
    was not sent, without the record number and without the final full stop, for example
    ``"the spin rate is none: no spin: select a club"`` or ``"no answer from 127.0.0.1:3112"``;
    empty for ``SENT`` and ``PENDING``. ``answer``: the answer of OpenGolfSim to a sent shot
    (``SendResult.answer``), empty when it gave none (no acknowledgement). ``notes``: the
    notes of the shot (the rule of the values, a failed capture check of issue #432).
    ``shot``: the payload that went or that would go; None when no payload was made.
    ``again``: see ``SendAgain``. ``earlier``: ``"sent"`` or ``"possibly sent"`` when an attempt
    before this one went or possibly went (OpenGolfSim has or possibly has the shot), else empty.
    ``carry_m``: the carry that OpenGolfSim calculated for this record, as it sent it. The help
    pages tell metres; nobody checked it with the real program. None: no result came
    that names the record with certainty (docs/opengolfsim-output.md, section 2.1). It stays
    after a second attempt until the result of that attempt comes.
    """

    record: int
    state: RecordSendState
    attempt: int = 1
    kind: SendKind | None = None
    reason: str = ""
    answer: str = ""
    notes: tuple[str, ...] = ()
    shot: OpenGolfSimShot | None = None
    again: SendAgain = SendAgain.NO
    earlier: str = ""
    carry_m: float | None = None

    @property
    def sent(self) -> bool:
        return self.state is RecordSendState.SENT

    @property
    def acknowledged(self) -> bool:
        """OpenGolfSim answered the sent shot."""
        return self.sent and bool(self.answer)

    @property
    def text(self) -> str:
        """The short text for the shot row and the history: ``"sending..."``, ``"sent"``,
        ``"sent (no acknowledgement)"`` or ``"not sent: <reason>"``. A second attempt adds
        ``" (attempt N)"``. After a send that did not go, ``earlier`` is also in the text:
        ``"not sent: <reason> (attempt 2); an earlier attempt was sent"``."""
        if self.state is RecordSendState.PENDING:
            text = "sending..."
        elif self.sent:
            text = "sent" if self.answer else "sent (no acknowledgement)"
        else:
            text = f"not sent: {self.reason}" if self.reason else "not sent"
        if self.attempt > 1:
            text += f" (attempt {self.attempt})"
        if self.state is RecordSendState.NOT_SENT and self.earlier:
            text += f"; an earlier attempt was {self.earlier}"
        return text


@dataclass(frozen=True, slots=True)
class SendEvent:
    """One finished send attempt of a shot record or of the test shot: the data of the event
    ``opengolfsim_send`` of ``events.jsonl``.

    The bridge gives one ``SendEvent`` to its ``on_send`` listener for each attempt that has
    an outcome: a sent shot, a shot that the output did not send, and a record that the gate
    or the rule of the values refused with a reason that the user sees. The quiet reasons
    (missed record, false trigger, bad capture, manual trigger) give no event. A ``PENDING``
    state gives no event.

    ``record``: the record number, None for the test shot. ``outcome``: ``"sent"`` or
    ``"not_sent"``. ``kind``: the value of the ``SendKind``, or ``"refused_by_rule"`` when no
    shot was given to the output. ``again``: this attempt was an action "send again"
    (``attempt`` >= 2). ``values``: the payload in the units of OpenGolfSim, None when no
    payload was made. ``file``: the analysis result file that gave the values
    (``"analysis.json"``), None for the test shot and for an analyzer result. ``origin``:
    ``"live"`` for the output of the app. ``host``, ``port``: the address of the output.
    ``played``: the session has the synthetic mark.
    """

    record: int | None
    outcome: str
    kind: str
    attempt: int = 1
    reason: str = ""
    answer: str = ""
    notes: tuple[str, ...] = ()
    values: OpenGolfSimShot | None = None
    file: str | None = None
    origin: str = "live"
    host: str = ""
    port: int = 0
    played: bool = False

    @property
    def again(self) -> bool:
        return self.attempt > 1

    def fields(self) -> dict[str, Any]:
        """The fields of the event ``opengolfsim_send`` (without ``utc`` and ``type``), in
        the sequence of the format document (shot record format, section 6.2).

        ``values`` has the keys of the OpenGolfSim payload: ``ballSpeed`` (mph),
        ``verticalLaunchAngle``, ``horizontalLaunchAngle``, ``spinAxis`` (degrees) and
        ``spinSpeed`` (rpm); it is null when no payload was made."""
        values: dict[str, float] | None = None
        if self.values is not None:
            values = {
                "ballSpeed": float(self.values.ball_speed_mph),
                "verticalLaunchAngle": float(self.values.vertical_launch_angle_deg),
                "horizontalLaunchAngle": float(self.values.horizontal_launch_angle_deg),
                "spinSpeed": float(self.values.spin_speed_rpm),
                "spinAxis": float(self.values.spin_axis_deg),
            }
        return {
            "record": self.record,
            "outcome": self.outcome,
            "kind": self.kind,
            "attempt": self.attempt,
            "again": self.again,
            "reason": self.reason,
            "answer": self.answer,
            "notes": list(self.notes),
            "values": values,
            "unit": "imperial",
            "file": self.file,
            "origin": self.origin,
            "host": self.host,
            "port": self.port,
            "played": self.played,
        }


def result_kind(result: SendResult | None) -> str:
    """``SendEvent.kind`` for a ``SendResult`` (None: the record was refused by a rule)."""
    return KIND_REFUSED_BY_RULE if result is None else str(result.kind.value)


@dataclass(frozen=True, slots=True)
class DeviceInputs:
    """The inputs of the rule of the device status (docs/opengolfsim-output.md, section 10).

    ``output_on``: the output is on and not closed. ``persistent``: the output keeps its
    connection (only this mode sends a device status). ``controller_ready``: the link to the
    controller is ready (``LinkStatus.ready``). ``arm_state``: ``ArmState.state`` ("idle",
    "armed", "bench", "stopped", "fault"). ``armed``: ``ArmState.armed``. ``unconfirmed``:
    ``ArmState.unconfirmed``. ``fault``: a fault window is open (``FaultRaised`` with no
    ``AcknowledgeFault`` yet). ``tee_enabled``: the tee watcher operates
    (``TeeEvent.enabled``). ``gate``: the ball gate ("open", "closed", "unknown": there is a gate
    and the core does not know its state, None: no gate).

    The defaults are the state before the first event of the core, with the output off: row 1 of
    the table, thus the status is None (no device message). With a persistent output on
    (``output_on=True``) the defaults give "busy": nothing is known yet.
    """

    output_on: bool = False
    persistent: bool = True
    controller_ready: bool = False
    arm_state: str = "idle"
    armed: bool = False
    unconfirmed: bool = False
    fault: bool = False
    tee_enabled: bool = False
    gate: str | None = None


@dataclass(frozen=True, slots=True)
class DeviceDecision:
    """The result of the rule of the device status. ``status``: ``"ready"``, ``"busy"``, or
    None (no device message: the output is off or in per-shot mode). ``reason``: the reason
    in words for the user, for example ``"not armed"``; ``row``: the number of the row of the
    table of section 10 that applied (1 to 10; row 2, no connection, is not a row of the rule:
    the output sends the status of now at the next connect)."""

    status: str | None
    reason: str
    row: int
