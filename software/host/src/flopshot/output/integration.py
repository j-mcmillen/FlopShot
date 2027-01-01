"""Capture-record integration for OpenGolfSim shot output (issue #59).

Bridges completed ``ShotRecord`` / ``analysis.json`` shot results to
``OpenGolfSimOutput`` without modifying capture assembly or raw recording.

The rule of the values (what is sent for each value status, the plausible ranges) is in
``flopshot.output.shotvalues``; ``OpenGolfSimConfig`` gives its options for the live output.
A shot record that is not sent for its values gives one status text and one message with the
reason (docs/opengolfsim-output.md, section 4).

The capture checks of the record are not a gate (issue #432): the analysis examined the images,
and the value status of the result is the gate. A failed capture check gives a note
(``capture_check_note``) in the texts of the shot. One exception (owner decision of 25 December
2026): a practice swing, where the ball did not move, is not sent (``practice_swing_reason``).

The bridge also gives the state objects of ``flopshot.output.sendstate`` (issue #425): the send
state of each record, one ``SendEvent`` for each finished attempt, the device status, and the
hold of a played session.
"""

from __future__ import annotations

import json
import logging
import math
import numbers
import struct
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Literal, cast

from flopshot.output.opengolfsim import (
    DEFAULT_HOST,
    DEFAULT_MAX_QUEUE,
    DEFAULT_PORT,
    DEVICE_BUSY,
    NO_ACKNOWLEDGEMENT,
    DeviceState,
    OpenGolfSimOutput,
    OpenGolfSimShot,
    SendKind,
    SendResult,
    validate_endpoint,
)
from flopshot.output.sendstate import (
    KIND_REFUSED_BY_RULE,
    MAX_RECORD_SENDS,
    OUTCOME_NOT_SENT,
    OUTCOME_SENT,
    REASON_PLAYED,
    DeviceDecision,
    LinkState,
    RecordSend,
    RecordSendState,
    SendAgain,
    SendEvent,
    result_kind,
    send_again_rule,
)
from flopshot.output.shotvalues import (
    DEFAULT_SPIN_IF_NONE,
    DEFAULT_SPIN_RPM,
    FORMAT_ANALYSIS,
    HLA_IF_NONE_REFUSE,
    HLA_IF_NONE_ZERO,
    MAX_SPIN_RPM,
    MPS_PER_MPH,
    ORIGIN_LIVE,
    REASON_NO_SPIN_LIVE,
    REFUSE_HLA_NONE,
    REFUSE_PARTIAL,
    REFUSE_SPIN_NONE,
    REFUSE_STATUS,
    SPIN_IF_NONE_POLICIES,
    STATUS_ESTIMATED,
    ShotDecision,
    ShotResult,
    ValueRules,
    check_result,
    decide_shot,
)
from flopshot.storage.model import Labels, MissedRecord, ShotRecord

__all__ = [
    "ANALYSIS_FILENAME",
    "CLOSE_WAIT_S",
    "FORMAT_ANALYSIS",
    "MAX_TIMEOUT_S",
    "MPS_PER_MPH",
    "OpenGolfSimBridge",
    "OpenGolfSimConfig",
    "OpenGolfSimShotOutcome",
    "OpenGolfSimSnapshot",
    "ShotDecision",
    "ShotResult",
    "ValueRules",
    "capture_check_note",
    "decide_shot",
    "failed_capture_checks",
    "is_eligible_record",
    "label_refusal",
    "live_reason",
    "load_live_analysis",
    "load_live_analysis_result",
    "practice_swing_reason",
    "shot_result_from_analysis",
]

log = logging.getLogger(__name__)

ANALYSIS_FILENAME = "analysis.json"

MAX_TIMEOUT_S = 10.0
"""The longest ``OpenGolfSimConfig.timeout_s`` (connect, write, wait for the answer). A worker
that the bridge retires can run for about two such times in per-shot mode."""
CLOSE_WAIT_S = 0.5
"""The longest wait of ``OpenGolfSimBridge.close()`` (the app end) for the worker thread. The
persistent worker ends within about ``IO_SLICE_S`` (0.1 s)."""

#: The reasons of ``is_eligible_record`` that stay quiet (debug log only): the user made the
#: record so (a label, a manual trigger) or it is not a shot. Each other reason is shown.
QUIET_REASONS = (
    "missed record",
    "not a shot record",
    "false trigger",
    "bad capture",
    "manual trigger",
)
#: The reason of ``is_eligible_record`` that is shown and that no setting changes: such a record
#: can never be sent (``SendAgain.NO``).
REASON_INCOMPLETE = "incomplete controller record"

PLAYED_WARNING = (
    "OpenGolfSim: this is a played session (synthetic shots). Its shots are not sent to "
    "OpenGolfSim without your permission."
)
"""The one warning of a played session whose shots the bridge holds back."""

#: The start of ``SendResult.text`` for each kind that is not "sent". ``RecordSend.reason`` and
#: ``SendEvent.reason`` are the text without it.
_REASON_PREFIX = {
    SendKind.NOT_SENT: "send failed (not sent): ",
    SendKind.CLOSED: "send failed (not sent): ",
    SendKind.REFUSED: "send failed: ",
    SendKind.FAILED: "send failed: ",
    SendKind.DROPPED: "send warning: ",
}

#: The capture checks that tell if a camera saw the ball in flight (``practice_swing_reason``).
BALL_SEEN_CHECKS = ("ball_seen_a", "ball_seen_b")
#: The quality flags of a result that does not show a moved ball with certainty.
#: ``ball_images_disagree`` (issue #627): some ball images do not agree with the ball path.
NO_MOVED_BALL_FLAGS = ("one_camera", "few_ball_images", "ball_images_disagree")

MessageLevel = Literal["info", "warning", "error"]
#: ``RecordSend.earlier``.
EARLIER_SENT = "sent"
EARLIER_POSSIBLY = "possibly sent"

ShotAnalyzer = Callable[[ShotRecord], "ShotResult | Mapping[str, Any] | None"]
OutputFactory = Callable[..., OpenGolfSimOutput]


def shot_result_from_analysis(
    data: Mapping[str, Any],
    *,
    record_number: int | None = None,
    analysis_file: str | None = ANALYSIS_FILENAME,
    require_live: bool = True,
    allow_estimated: bool = False,
    rules: ValueRules | None = None,
) -> ShotResult | None:
    """Build a ``ShotResult`` from an ``analysis.json`` object (format §12.9), or None.

    The rule of the values of ``flopshot.output.shotvalues`` (``decide_shot``). Without
    ``rules``: the origin ``"live"`` only (each origin if not ``require_live``), estimated
    values only with ``allow_estimated``, an HLA ``"none"`` as 0 with a note, a spin rate
    ``"none"`` with the policy ``DEFAULT_SPIN_IF_NONE``. Use ``decide_shot`` for the reason of
    a refusal."""
    if rules is None:
        rules = ValueRules(
            allow_estimated=allow_estimated,
            origins=(ORIGIN_LIVE,) if require_live else None,
        )
    return decide_shot(data, rules, record_number=record_number, analysis_file=analysis_file).result


def load_live_analysis(
    record_folder: Path,
    rules: ValueRules | None = None,
    *,
    record_number: int | None = None,
) -> ShotDecision:
    """The rule of the values for ``analysis.json`` of a finished record folder."""
    path = Path(record_folder) / ANALYSIS_FILENAME
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return ShotDecision(
            None, reason="no live analysis result (analysis.json)", refusal="no file"
        )
    except (OSError, UnicodeDecodeError) as exc:
        return ShotDecision(None, reason=f"analysis.json cannot be read ({exc})", refusal="file")
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        return ShotDecision(None, reason=f"analysis.json is not JSON ({exc})", refusal="file")
    except ValueError as exc:  # an integer with too many digits for Python
        return ShotDecision(None, reason=f"analysis.json cannot be read ({exc})", refusal="file")
    try:
        return decide_shot(
            data,
            rules or ValueRules(),
            record_number=record_number,
            analysis_file=ANALYSIS_FILENAME,
        )
    except (OverflowError, ValueError) as exc:  # an integer that is too large for a float
        return ShotDecision(None, reason=f"analysis.json cannot be read ({exc})", refusal="file")


def load_live_analysis_result(
    record_folder: Path,
    *,
    record_number: int | None = None,
    allow_estimated: bool = False,
) -> ShotResult | None:
    """Read ``analysis.json`` from a finished record folder if live and eligible."""
    rules = ValueRules(allow_estimated=allow_estimated)
    return load_live_analysis(record_folder, rules, record_number=record_number).result


def live_reason(decision: ShotDecision) -> str:
    """The reason of a refusal for the user of the live output (with the setting to change)."""
    reason = decision.reason or "not sent"
    if decision.refusal == REFUSE_SPIN_NONE:
        return f"{reason}: {REASON_NO_SPIN_LIVE}"
    if (decision.refusal == REFUSE_STATUS and decision.status == STATUS_ESTIMATED) or (
        decision.refusal == REFUSE_PARTIAL
    ):
        return f"{reason} (allow estimated values to send it)"
    if decision.refusal == REFUSE_HLA_NONE:
        return f"{reason} (direction not measured)"
    return reason


@dataclass(frozen=True, slots=True)
class OpenGolfSimConfig:
    """Configuration for the OpenGolfSim output integration.

    The rule of the values (``flopshot.output.shotvalues``):

    - ``allow_estimated`` (default True: most shots are estimated today): also send an
      estimated ball speed, VLA, HLA and spin rate, and a ``"partial"`` result. Off: ball speed
      and VLA must be measured, HLA and spin rate measured or absent. Two estimated spin rates
      go in both positions, each with its note: the spin of the spin model (method
      ``"model"``, the only spin of a ball that is not marked) and the spin measured from a
      marked ball (method ``"pattern"``, Vision 8). An estimated spin rate of another method
      is not sent with the switch off.
    - ``hla_if_none``: ``"zero"`` (default: send 0 with the note "direction not measured: sent
      as 0") or ``"refuse"``.
    - ``spin_if_none``: ``"refuse"`` (default ``DEFAULT_SPIN_IF_NONE``: do not send, the reason
      is "no spin: select a club"), ``"default"`` (send ``spin_default_rpm``) or ``"zero"``.
    """

    enabled: bool = False
    host: str = DEFAULT_HOST
    port: int = DEFAULT_PORT
    timeout_s: float = 2.0
    persistent: bool = True
    send_manual: bool = False
    allow_estimated: bool = True
    max_queue: int = DEFAULT_MAX_QUEUE
    hla_if_none: str = HLA_IF_NONE_ZERO
    spin_if_none: str = DEFAULT_SPIN_IF_NONE
    spin_default_rpm: float = DEFAULT_SPIN_RPM
    #: The user permits the send of the shots of a played (synthetic) session (issue #425,
    #: docs/opengolfsim-output.md, section 13). Off: the output holds these records back.
    send_played: bool = False

    def __post_init__(self) -> None:
        clean_host, clean_port = validate_endpoint(self.host, self.port)
        object.__setattr__(self, "host", clean_host)
        object.__setattr__(self, "port", clean_port)
        if not isinstance(self.timeout_s, numbers.Real) or isinstance(self.timeout_s, bool):
            raise ValueError("timeout_s must be a number")
        if not math.isfinite(float(self.timeout_s)) or self.timeout_s <= 0:
            raise ValueError("timeout_s must be finite and positive")
        if self.timeout_s > MAX_TIMEOUT_S:
            raise ValueError(f"timeout_s must not be more than {MAX_TIMEOUT_S:g} s")
        if (
            not isinstance(self.max_queue, int)
            or isinstance(self.max_queue, bool)
            or self.max_queue < 1
        ):
            raise ValueError("max_queue must be a positive integer")
        if self.hla_if_none not in (HLA_IF_NONE_ZERO, HLA_IF_NONE_REFUSE):
            raise ValueError("hla_if_none must be 'zero' or 'refuse'")
        if self.spin_if_none not in SPIN_IF_NONE_POLICIES:
            raise ValueError(f"spin_if_none must be one of {', '.join(SPIN_IF_NONE_POLICIES)}")
        if (
            not isinstance(self.spin_default_rpm, numbers.Real)
            or isinstance(self.spin_default_rpm, bool)
            or not 0 <= float(self.spin_default_rpm) <= MAX_SPIN_RPM
        ):
            raise ValueError(f"spin_default_rpm must be from 0 to {MAX_SPIN_RPM:.0f} rpm")

    def value_rules(self) -> ValueRules:
        """The options of the rule of the values for the live output."""
        return ValueRules(
            allow_estimated=self.allow_estimated,
            origins=(ORIGIN_LIVE,),
            hla_if_none=self.hla_if_none,
            spin_if_none=self.spin_if_none,
            spin_default_rpm=float(self.spin_default_rpm),
        )


@dataclass(frozen=True, slots=True)
class OpenGolfSimShotOutcome:
    """The outcome of one shot that the bridge submitted (docs/opengolfsim-output.md, section 9).

    ``shot``: the values of the payload exactly as the bridge gave them to the output (mph,
    degrees, rpm), after the rule of the values (for example HLA 0 or the default spin).
    ``record``: the record number, None for the test shot. ``test_number``: the number of the
    test shot in the bridge (1, 2, ...), 0 for a record. ``notes``: the notes of this shot (the
    notes of the rule of the values, then the note of the failed capture checks).
    ``result``: the ``SendResult`` of this shot, from the output or from the bridge.
    ``sent``: the output wrote the shot. ``outcome``: the text of the result, for example
    ``"sent: shot echoed"`` or ``"send failed (not sent): timed out"``."""

    shot: OpenGolfSimShot
    record: int | None
    notes: tuple[str, ...]
    result: SendResult
    test_number: int = 0

    @property
    def sent(self) -> bool:
        return self.result.sent

    @property
    def outcome(self) -> str:
        return self.result.text

    @property
    def is_test_shot(self) -> bool:
        return self.record is None

    @property
    def ball_speed_mps(self) -> float:
        return float(self.shot.ball_speed_mph) * MPS_PER_MPH


@dataclass(frozen=True, slots=True)
class OpenGolfSimSnapshot:
    """Latest OpenGolfSim output status for core events and UI.

    ``notes``: the notes of the last sent shot (what the rule of the values replaced, and the
    failed capture checks).
    ``last_refusal``: the text of the last shot record that was not sent, with its reason.
    ``last_sent_shot``: the last shot that the output sent (a record or the test shot), with
    the values that went and the notes of that shot. The UI shows these values: they belong to
    the shot, not to the settings of now. ``last_test_shot``: the outcome of the last test
    shot (sent or not), for the result text of the button "Send test shot"."""

    enabled: bool
    connected: bool
    host: str
    port: int
    state: str
    text: str
    last_error: str | None = None
    last_sent_record: int | None = None
    last_result: dict[str, Any] | None = None
    notes: tuple[str, ...] = ()
    last_refusal: str | None = None
    last_sent_shot: OpenGolfSimShotOutcome | None = None
    last_test_shot: OpenGolfSimShotOutcome | None = None
    #: Issue #425 (``flopshot.output.sendstate``). ``link``: the state of the connection, for
    #: the badge of the main window. ``sends``: the send state of the newest shot records (at
    #: most ``MAX_RECORD_SENDS``, the oldest first; one entry for each record: its last
    #: attempt). ``device_status``: the device status that OpenGolfSim has or gets at the next
    #: connect ("ready", "busy"; None: no device message, because the output is off, closed or
    #: in per-shot mode), with ``device_reason`` in words (the reason of the last
    #: ``DeviceDecision``). ``played_held``: the output is on, the session is a played session
    #: and the output holds its records back (``OpenGolfSimConfig.send_played`` is off).
    link: LinkState = LinkState.OFF
    sends: tuple[RecordSend, ...] = ()
    device_status: str | None = None
    device_reason: str = ""
    played_held: bool = False
    #: The record that ``last_result`` belongs to. None: it is not proved
    #: (docs/opengolfsim-output.md, section 2.1).
    last_result_record: int | None = None
    #: Each snapshot of a bridge has a larger number than the one before. The snapshots of the
    #: worker and of the core thread can come to the listener in another order.
    sequence: int = field(default=0, compare=False)


def label_refusal(labels: Labels) -> str:
    """The report of the labels that stops each send of the record, or empty."""
    if labels.false_trigger:
        return "false trigger"
    return "bad capture" if labels.bad_capture else ""


def is_eligible_record(record: object, *, allow_manual: bool = False) -> tuple[bool, str]:
    """Check whether a completed record may be sent to OpenGolfSim.

    The capture checks (``checks``) are not a gate: refer to ``failed_capture_checks``."""
    if isinstance(record, MissedRecord):
        return False, "missed record"
    if not isinstance(record, ShotRecord):
        return False, "not a shot record"
    if record.controller_record is None:
        return False, REASON_INCOMPLETE
    report = label_refusal(record.labels)
    if report:
        return False, report
    trigger = (
        record.trigger if record.trigger is not None else record.controller_record.get("trigger")
    )
    if trigger == "manual" and not allow_manual:
        return False, "manual trigger"
    return True, ""


def _check_results(record: ShotRecord) -> list[Mapping[str, Any]] | None:
    """The usable entries of ``checks.results``; None if the record has no such list."""
    checks = record.checks
    results = checks.get("results") if isinstance(checks, Mapping) else None
    if not isinstance(results, list):
        return None
    return [r for r in results if isinstance(r, Mapping)]


def failed_capture_checks(record: ShotRecord) -> tuple[str, ...]:
    """The names of the failed capture checks of ``record``, in the order of ``checks.results``.

    Each stored check whose ``pass`` is not ``True`` is in the list, one time: the checks that
    are required for the verdict (``required`` true, for example ``radar_data``) and the other
    checks (for example ``ball_seen_a``, ``impact_time``). A check that is not in ``results``
    and an entry whose name is not a text are not in the list. Empty if all checks pass, or if
    the record has no checks."""
    names = (r.get("name") for r in _check_results(record) or () if r.get("pass") is not True)
    return tuple(dict.fromkeys(n for n in names if isinstance(n, str) and n))


def capture_check_note(record: ShotRecord) -> str | None:
    """One note with the names of all the failed capture checks of ``record``, for example
    ``"capture check failed: radar_data, ball_seen_a"``. If no failed check has a name but the
    verdict of the checks is not ``"pass"`` (a damaged record): ``"capture verdict: fail"``.
    None if no check failed."""
    failed = failed_capture_checks(record)
    if failed:
        return f"capture check failed: {', '.join(failed)}"
    checks = record.checks
    verdict = checks.get("verdict") if isinstance(checks, Mapping) else None
    return None if verdict is None or verdict == "pass" else f"capture verdict: {verdict}"


def _check_notes(record: ShotRecord) -> tuple[str, ...]:
    """``capture_check_note`` as a tuple of notes (empty: no note)."""
    note = capture_check_note(record)
    return () if note is None else (note,)


def practice_swing_reason(record: ShotRecord, decision: ShotDecision) -> str | None:
    """The reason why ``record`` is a practice swing (the ball did not move), or None.

    Owner decision of 25 December 2026: a shot is sent only if the ball moves. A record is a
    practice swing when both are true:

    - No camera saw the ball in flight: ``ball_seen_a`` and ``ball_seen_b`` do not pass. A check
      that is not in the list ``checks.results`` did not pass. A record without that list has no
      information about the ball: the rule does not apply to it.
    - The result does not show a moved ball with certainty: a flag of ``NO_MOVED_BALL_FLAGS``
      applies to the ball (``ShotDecision.ball_flags``). A ``ShotResult`` object of an analyzer
      has no flags: the rule does not apply to it."""
    results = _check_results(record)
    if results is None:
        return None
    if any(r.get("name") in BALL_SEEN_CHECKS and r.get("pass") is True for r in results):
        return None
    flags = [name for name in decision.ball_flags if name in NO_MOVED_BALL_FLAGS]
    if not flags:
        return None
    return (
        "practice swing: the ball did not move (no ball image in camera A or B; "
        f"analysis flags: {', '.join(flags)})"
    )


@dataclass(frozen=True, slots=True)
class _Attempt:
    """One attempt to send a record, before its outcome. ``number``: 1, 2, ... ``file``: the
    analysis result file that gives the values (None: an analyzer result, or no file).
    ``by_user``: the attempt is the user action ``send_again``."""

    number: int = 1
    file: str | None = None
    by_user: bool = False


@dataclass(frozen=True, slots=True)
class _Pending:
    """A submitted shot that has no outcome yet (``OpenGolfSimBridge._pending_records``).

    ``attempt``, ``file``, ``host``, ``port`` and ``played`` go into its ``SendEvent``: they
    belong to the attempt, also if the configuration changes before the outcome."""

    shot: OpenGolfSimShot
    record: int | None
    notes: tuple[str, ...]
    test_number: int = 0
    attempt: _Attempt = _Attempt()
    host: str = ""
    port: int = 0
    played: bool = False

    def outcome(self, result: SendResult) -> OpenGolfSimShotOutcome:
        return OpenGolfSimShotOutcome(self.shot, self.record, self.notes, result, self.test_number)


def _result_reason(result: SendResult) -> str:
    """Why the shot was not sent, for ``RecordSend.reason``: the text of the result without
    its start ("send failed ...: ") and without the final full stop. Empty for a sent shot."""
    if result.sent:
        return ""
    return result.text.removeprefix(_REASON_PREFIX[result.kind]).removesuffix(".")


def _result_answer(result: SendResult) -> str:
    """The answer of OpenGolfSim, empty when it gave none. The output gives a text
    ("no acknowledgement") as the answer in that case."""
    return "" if result == NO_ACKNOWLEDGEMENT else result.answer


#: The keys of the five values in a ``shot`` message and in ``data.shot`` of a ``result``.
_SHOT_KEYS = (
    "ballSpeed",
    "verticalLaunchAngle",
    "horizontalLaunchAngle",
    "spinSpeed",
    "spinAxis",
)
#: These outcomes tell that OpenGolfSim does not have the shot: no result belongs to it.
_NEVER_PLAYED = frozenset({SendKind.NOT_SENT, SendKind.CLOSED, SendKind.DROPPED, SendKind.REFUSED})


#: A larger carry is not plausible, in metres and in yards: the app does not use it.
MAX_CARRY = 1000.0


def _shot_key(values: object) -> tuple[float, ...] | None:
    """The five values of a shot as 32-bit floats, to compare a ``result`` with a sent shot.
    OpenGolfSim keeps them in that precision (11.1 comes back as 11.100000381469727). None: a
    value is missing or is not a finite number."""
    if not isinstance(values, Mapping):
        return None
    key = []
    for name in _SHOT_KEYS:
        value = values.get(name)
        if isinstance(value, bool) or not isinstance(value, int | float):
            return None
        try:
            (short,) = struct.unpack("<f", struct.pack("<f", value))
        except (OverflowError, struct.error):  # too large
            return None
        if not math.isfinite(short):
            return None
        key.append(short)
    return tuple(key)


def _carry_m(result: Mapping[str, Any]) -> float | None:
    """The carry of a ``result`` as OpenGolfSim sent it, or None if it is not a number from 0 to
    ``MAX_CARRY``."""
    value = result.get("carry")
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    try:
        carry = float(value)
    except OverflowError:
        return None
    if not 0 <= carry <= MAX_CARRY:  # also NaN
        return None
    return carry + 0.0  # -0.0 is 0.0


@dataclass(slots=True)
class _Played:
    """A shot that OpenGolfSim has or possibly has. ``record`` None: a test shot.
    ``answered``: its ``result`` came. ``carry``: the carry of the last ``result`` with these
    values, None before it."""

    key: tuple[float, ...] | None
    record: int | None
    answered: bool = False
    carry: float | None = None


def _record_name(number: int, attempt: int) -> str:
    """The record in a message: the second attempt and the next ones show their number."""
    return f"record {number}" if attempt <= 1 else f"record {number} (attempt {attempt})"


class OpenGolfSimBridge:
    """Record consumer and lifecycle bridge for OpenGolfSim output (issue #59).

    May be passed directly as a ``CaptureApp`` record consumer or managed by
    ``CaptureApp`` when ``OpenGolfSimConfig`` is enabled.

    The non-blocking rule (docs/opengolfsim-output.md, section 5): the core thread calls
    ``configure``, ``__call__``, ``on_analysis_written``, ``send_again``, ``send_test_shot``,
    ``set_device_status``, ``set_played``, ``set_labels``, ``snapshot``, ``record_send`` and
    ``close``. None of them waits on the network or on the worker thread, except ``close`` (the
    app end): it waits at most ``CLOSE_WAIT_S``, and each shot that has no outcome gets one
    (issue #243).
    ``configure`` retires the old output without a wait: its daemon worker ends by itself, and
    the bridge ignores each later status of it (a generation number), except the outcome of a
    shot: it gives its message, its send state and its event (each attempt gets exactly one
    outcome that the user sees).

    Each submitted shot has a token (``OpenGolfSimOutput.submit``); the outcome of a shot
    (sent, no acknowledgement, failed, dropped because the queue is full) names its token, and
    the bridge finds the record and the attempt by the token.

    The send state of each record (``RecordSend``, issue #425): the bridge makes attempt 1 by
    itself, one time for each record. Only the user action ``send_again`` makes a later attempt.
    ``record_send`` gives the state of each record of the session, ``snapshot().sends`` those of
    the ``MAX_RECORD_SENDS`` largest record numbers. Each change of a state gives a status.

    The listeners ``on_status``, ``on_message`` and ``on_send`` are called without a lock, from
    the worker thread or from the thread that calls the bridge. ``on_send`` gets one
    ``SendEvent`` for each finished attempt of a record and of the test shot. An exception of a
    listener goes to the log and does not stop the bridge.

    ``device`` and ``played``: the state of now, as ``set_device_status`` and ``set_played``
    give it later. The output of an enabled configuration starts in the constructor: with these
    two values its first device status and its first snapshot are correct.
    """

    def __init__(
        self,
        config: OpenGolfSimConfig | None = None,
        *,
        analyzer: ShotAnalyzer | None = None,
        on_status: Callable[[OpenGolfSimSnapshot], None] | None = None,
        on_message: Callable[[MessageLevel, str], None] | None = None,
        output_factory: OutputFactory | None = None,
        on_send: Callable[[SendEvent], None] | None = None,
        device: DeviceDecision | None = None,
        played: bool = False,
    ) -> None:
        self._config = config or OpenGolfSimConfig()
        self._analyzer = analyzer
        self._on_status = on_status
        self._on_message = on_message
        self._on_send = on_send
        self._output_factory: OutputFactory = output_factory or OpenGolfSimOutput
        self._lock = threading.Lock()
        #: Makes each retire-and-start sequence of ``configure`` one step (two threads that
        #: call ``configure`` together). No network wait is made while it is held.
        self._config_lock = threading.RLock()
        self._output: OpenGolfSimOutput | None = None
        self._closed = False
        #: ``close`` runs: the output stops and the bridge takes only the outcomes of the shots.
        self._closing = False
        #: The send state of each record that had an attempt: its last attempt, by the record
        #: number. A record in it gets no second attempt by itself.
        self._sends: dict[int, RecordSend] = {}
        #: The attempts of each record that went (``EARLIER_SENT``) or possibly went
        #: (``EARLIER_POSSIBLY``): a second send needs a confirmation, also after a later
        #: attempt that did not go.
        self._possibly_there: dict[int, dict[int, str]] = {}
        #: The records with the label "false trigger" or "bad capture" now (``set_labels``).
        self._reported: set[int] = set()
        self._device: DeviceDecision | None = device
        self._played = bool(played)
        self._played_warned = False
        self._link = LinkState.CONNECTING
        self._connected = False
        self._state = "disabled" if not self._config.enabled else "starting"
        self._text = "OpenGolfSim output is off." if not self._config.enabled else "Starting..."
        self._last_error: str | None = None
        self._last_sent_record: int | None = None
        self._last_result: dict[str, Any] | None = None
        self._last_result_record: int | None = None
        #: The shots of the session that OpenGolfSim has or possibly has, by their token, also
        #: after a change of the output: the ``result`` can come over the next connection.
        self._played_shots: dict[int, _Played] = {}
        #: Each submitted shot that has no outcome yet, by the token of the shot
        #: (``OpenGolfSimOutput.submit``): its payload, its record (None: a test shot), its
        #: attempt, its notes and its test number. The token is unique across outputs: a late
        #: outcome of a retired output finds its record.
        self._pending_records: dict[int, _Pending] = {}
        self._next_token = 0
        self._test_count = 0
        self._last_sent_shot: OpenGolfSimShotOutcome | None = None
        self._last_test_shot: OpenGolfSimShotOutcome | None = None
        self._notes: tuple[str, ...] = ()
        self._last_refusal: str | None = None
        #: The number of the current output; a status of an older output is ignored.
        self._generation = 0
        self._snapshots = 0  # the number of the last snapshot

        if self._config.enabled:
            self._start_output(self._config)
            self._warn_played()

    @property
    def config(self) -> OpenGolfSimConfig:
        with self._lock:
            return self._config

    def snapshot(self) -> OpenGolfSimSnapshot:
        with self._lock:
            return self._snapshot_locked()

    def record_send(self, number: int) -> RecordSend | None:
        """The send state of record ``number`` after its last attempt. None: the record had no
        attempt (also a record with a quiet reason, ``QUIET_REASONS``)."""
        with self._lock:
            return self._sends.get(number)

    def _on_locked(self) -> bool:
        return self._config.enabled and not self._closed

    def _held_locked(self) -> bool:
        """The output is on and holds the records of a played session back."""
        return self._on_locked() and self._played and not self._config.send_played

    def _device_locked(self) -> DeviceState | None:
        """The device status that a persistent output has or gets: "busy" while no status is
        known. None: no device message (off, closed, per-shot mode)."""
        if not self._on_locked() or not self._config.persistent:
            return None
        status = None if self._device is None else self._device.status
        return DEVICE_BUSY if status is None else cast(DeviceState, status)

    def _snapshot_locked(self) -> OpenGolfSimSnapshot:
        c = self._config
        self._snapshots += 1
        return OpenGolfSimSnapshot(
            enabled=c.enabled,
            connected=self._connected,
            host=c.host,
            port=c.port,
            state=self._state,
            text=self._text,
            last_error=self._last_error,
            last_sent_record=self._last_sent_record,
            last_result=dict(self._last_result) if self._last_result is not None else None,
            notes=self._notes,
            last_refusal=self._last_refusal,
            last_sent_shot=self._last_sent_shot,
            last_test_shot=self._last_test_shot,
            link=self._link if self._on_locked() else LinkState.OFF,
            sends=tuple(self._sends[n] for n in sorted(self._sends)[-MAX_RECORD_SENDS:]),
            device_status=self._device_locked(),
            device_reason="" if self._device is None or self._closed else self._device.reason,
            last_result_record=self._last_result_record,
            played_held=self._held_locked(),
            sequence=self._snapshots,
        )

    def _emit_status(self, snap: OpenGolfSimSnapshot) -> None:
        if self._on_status is not None:
            try:
                self._on_status(snap)
            except Exception:
                log.exception("opengolfsim: status listener failed")

    def _emit_message(self, level: MessageLevel, text: str) -> None:
        if self._on_message is not None:
            try:
                self._on_message(level, text)
            except Exception:
                log.exception("opengolfsim: message listener failed")

    def _emit_send(self, event: SendEvent) -> None:
        if self._on_send is not None:
            try:
                self._on_send(event)
            except Exception:
                log.exception("opengolfsim: send listener failed")

    def _start_output(self, cfg: OpenGolfSimConfig) -> None:
        with self._config_lock:
            self._start_output_locked(cfg)

    def _start_output_locked(self, cfg: OpenGolfSimConfig) -> None:
        with self._lock:
            if self._closed or self._closing:
                return  # no output starts during the close or after it
            self._generation += 1
            gen = self._generation
            device = self._device_locked() if cfg.persistent else None
        out = self._output_factory(
            cfg.host,
            cfg.port,
            timeout_s=cfg.timeout_s,
            persistent=cfg.persistent,
            max_queue=cfg.max_queue,
            initial_device_status=device,
            on_status=lambda text: self._handle_output_status(text, gen),
            on_event=lambda event: self._handle_output_event(event, gen),
            on_shot_status=lambda token, result: self._handle_shot_status(token, result, gen),
        )
        with self._lock:
            if gen != self._generation or self._closed or self._closing:
                retired = True
            else:
                retired = False
                self._output = out
            device_now = self._device_locked()
        if retired:
            out.close(0.0)
            return
        with self._lock:
            self._connected = False
            self._link = LinkState.CONNECTING
            self._state = "connecting"
            self._text = f"OpenGolfSim {cfg.host}:{cfg.port}: connecting..."
            snap = self._snapshot_locked()
        self._emit_status(snap)
        if cfg.persistent:
            if device_now is not None and device_now != device:
                out.set_device_status(device_now)  # it changed while the output was made
            out.start()

    def configure(self, config: OpenGolfSimConfig) -> None:
        """Apply new configuration, restarting or stopping the output client.

        A change of only the rule of the values, ``send_manual`` or ``send_played`` keeps the
        output and its connection. A record that was not sent does not go by itself after a
        change: the user can send it again (``send_again``).

        The retire-and-start sequence is one step (``_config_lock``): a second ``configure``
        from another thread waits for it. No step of it waits on the network."""
        with self._config_lock:
            self._configure(config)
        self._warn_played()

    def _configure(self, config: OpenGolfSimConfig) -> None:
        old_output: OpenGolfSimOutput | None = None
        restart = False
        with self._lock:
            if self._closed or self._closing:
                # The bridge closes (``close`` waits for the worker without the lock) or it
                # is closed: no new output starts.
                return
            prev = self._config
            same_endpoint = (
                prev.enabled == config.enabled
                and prev.host == config.host
                and prev.port == config.port
                and prev.timeout_s == config.timeout_s
                and prev.persistent == config.persistent
                and prev.max_queue == config.max_queue
            )
            held = self._held_locked()
            self._config = config
            snap: OpenGolfSimSnapshot | None = None
            if same_endpoint:
                if self._held_locked() == held:
                    return
                snap = self._snapshot_locked()  # the permission of a played session changed
            else:
                old_output, self._output = self._output, None
                # Each later status of the old output is ignored, except the outcome of a shot
                # (``_handle_shot_status``).
                self._generation += 1
                self._link = LinkState.CONNECTING
                if not config.enabled:
                    self._connected = False
                    self._state = "disabled"
                    self._text = "OpenGolfSim output is off."
                    snap = self._snapshot_locked()
                else:
                    restart = True
        if old_output is not None:
            # No wait (the non-blocking rule): the daemon worker ends by itself.
            old_output.close(0.0)
        if snap is not None:
            self._emit_status(snap)
        if restart:
            self._start_output(config)

    def __call__(self, record: ShotRecord | MissedRecord) -> None:
        """RecordConsumer entry point called in the core thread."""
        with self._lock:
            if self._closed or not self._config.enabled:
                return
            cfg = self._config
            analyzer = self._analyzer
            done = isinstance(record, ShotRecord) and record.number in self._sends
        if done:
            return

        if not self._eligible(record, cfg):
            return

        assert isinstance(record, ShotRecord)
        if analyzer is None:
            return  # the result comes from analysis.json (on_analysis_written)
        try:
            raw = analyzer(record)
        except Exception as exc:
            msg = f"OpenGolfSim analysis failed for record {record.number}: {exc}"
            self._record_error(msg)
            self._emit_message("warning", msg)
            return
        if raw is None:
            return
        decision = self._coerce_result(raw, record.number, cfg)
        self._deliver(decision, record, _Attempt())

    def on_analysis_written(self, record: ShotRecord, record_folder: Path) -> bool:
        """Send shot data from ``analysis.json`` after it is written to disk."""
        with self._lock:
            if self._closed or not self._config.enabled:
                return False
            if record.number in self._sends:
                return False
            cfg = self._config
        if not self._eligible(record, cfg):
            return False
        decision = load_live_analysis(record_folder, cfg.value_rules(), record_number=record.number)
        return self._deliver(decision, record, self._file_attempt(decision))

    def send_again(
        self, record: ShotRecord, record_folder: Path, *, confirmed: bool = False
    ) -> bool:
        """The user action "Send the last shot again". The bridge never calls it by itself.

        It reads ``analysis.json`` again and applies ``is_eligible_record`` and the rule of the
        values with the configuration of now, and the hold of a played session. True: the shot
        went into the queue of the output (its state is ``PENDING``, its outcome comes later).

        The attempt number is the number of the last attempt + 1. A record that had no attempt
        (``record_send`` gives None: the output was off, or its reason was quiet) gets attempt 1.

        Refused, with one warning message that gives the reason, and with no attempt (no change
        of the ``RecordSend``, no ``SendEvent``):

        - the bridge is closed or the output is off;
        - the last attempt has no outcome yet;
        - the record can never be sent (``is_eligible_record``: a missed-shot record, a false
          trigger, a bad capture, an incomplete controller record, or a manual trigger with
          ``send_manual`` off);
        - OpenGolfSim has the shot or possibly has it (``SendAgain.CONFIRM``), and ``confirmed``
          is False;
        - the record had no attempt and has no ``analysis.json`` yet: attempt 1 stays for the
          live analysis, which possibly still operates.

        A refusal by the rule of the values or by the hold is a finished attempt: it gives a new
        ``NOT_SENT`` state, a ``SendEvent`` and a warning message."""
        number = getattr(record, "number", None)
        with self._lock:
            cfg = self._config
            last = self._sends.get(record.number) if isinstance(record, ShotRecord) else None
            possibly_there = number in self._possibly_there
            closed = self._closed or self._closing
            off = not cfg.enabled or self._output is None
        eligible, gate = is_eligible_record(record, allow_manual=cfg.send_manual)
        reason: str | None = None
        if closed:
            reason = "the output is closed"
        elif off:
            reason = "the output is off"
        elif last is not None and last.state is RecordSendState.PENDING:
            reason = "the last send has no outcome yet"
        elif not eligible:
            reason = gate
        elif possibly_there and not confirmed:
            reason = "OpenGolfSim has the shot or possibly has it, and the user did not confirm"
        if reason is None:
            decision = load_live_analysis(record_folder, cfg.value_rules(), record_number=number)
            if last is not None or decision.refusal != "no file":
                attempt = self._file_attempt(decision, 1 if last is None else last.attempt + 1)
                return self._deliver(decision, record, replace(attempt, by_user=True))
            reason = live_reason(decision)
        self._emit_message("warning", f"OpenGolfSim record {number} not sent again: {reason}.")
        return False

    @staticmethod
    def _file_attempt(decision: ShotDecision, number: int = 1) -> _Attempt:
        """The attempt whose values come from ``analysis.json``."""
        return _Attempt(number, None if decision.refusal == "no file" else ANALYSIS_FILENAME)

    def _may_begin_locked(self, record_number: int, attempt: _Attempt) -> bool:
        """The attempt is the next one of the record, and the one before it has its outcome.
        Of two calls for the same attempt (two threads), only the first one goes on."""
        last = self._sends.get(record_number)
        if last is None:
            return attempt.number == 1
        return last.attempt == attempt.number - 1 and last.state is not RecordSendState.PENDING

    def _eligible(self, record: ShotRecord | MissedRecord, cfg: OpenGolfSimConfig) -> bool:
        """``is_eligible_record``; a reason that is not in ``QUIET_REASONS`` is reported."""
        ok, reason = is_eligible_record(record, allow_manual=cfg.send_manual)
        if ok:
            return True
        number = getattr(record, "number", None)
        log.debug("opengolfsim: skip record %s (%s)", number, reason)
        if reason not in QUIET_REASONS and isinstance(record, ShotRecord):
            self._report_not_sent(
                record.number, reason, "warning", _Attempt(), notes=_check_notes(record)
            )
        return False

    def _deliver(self, decision: ShotDecision, record: ShotRecord, attempt: _Attempt) -> bool:
        """Send the shot, or report the reason: a refusal of the rule of the values, then the
        practice swing rule. The two texts name the failed capture checks."""
        record_number = record.number
        check_notes = _check_notes(record)
        if decision.debug_notes:
            log.debug("opengolfsim: record %s: %s", record_number, "; ".join(decision.debug_notes))
        if decision.result is None:
            quiet = decision.refusal == "no file" and not attempt.by_user
            level: MessageLevel = "info" if quiet else "warning"
            self._report_not_sent(
                record_number, live_reason(decision), level, attempt, notes=check_notes
            )
            return False
        practice_swing = practice_swing_reason(record, decision)
        if practice_swing is not None:
            self._report_not_sent(
                record_number, practice_swing, "warning", attempt, notes=check_notes
            )
            return False
        return self._submit_result(decision.result, record_number, check_notes, attempt)

    def _report_not_sent(
        self,
        record_number: int,
        reason: str,
        level: MessageLevel | None,
        attempt: _Attempt,
        *,
        notes: tuple[str, ...] = (),
        shot: OpenGolfSimShot | None = None,
    ) -> None:
        """A finished attempt of a record that the gate, the rule of the values or the hold of a
        played session refused: its send state, one status text, one event and one message
        (``level`` None: no message). ``shot``: the payload that would go, if there is one.
        ``notes``: also in the text, but not with a ``shot`` (they tell about values that did
        not go)."""
        name = _record_name(record_number, attempt.number)
        shown = "; ".join((reason, *notes)) if shot is None else reason
        text = f"OpenGolfSim {name} not sent: {shown}."
        reason = reason.removesuffix(".")
        with self._lock:
            if self._closed or not self._may_begin_locked(record_number, attempt):
                return
            self._set_send_locked(
                RecordSend(
                    record_number,
                    RecordSendState.NOT_SENT,
                    attempt.number,
                    reason=reason,
                    notes=notes,
                    shot=shot,
                )
            )
            event = SendEvent(
                record_number,
                OUTCOME_NOT_SENT,
                KIND_REFUSED_BY_RULE,
                attempt.number,
                reason=reason,
                notes=notes,
                values=shot,
                file=attempt.file,
                host=self._config.host,
                port=self._config.port,
                played=self._played,
            )
            self._state = "skipped"
            self._text = text
            self._last_refusal = text
            snap = self._snapshot_locked()
        self._emit_status(snap)
        self._emit_send(event)
        if level is not None:
            self._emit_message(level, text)

    def _set_send_locked(self, send: RecordSend) -> None:
        """Keep the new send state of a record, with its ``again`` and ``earlier`` (the caller
        holds the lock).

        ``send_again_rule``, and: a record that can never be sent and a record with the label
        "false trigger" or "bad capture" get ``NO``; a record that went or possibly went in one
        of its attempts stays at ``CONFIRM``."""
        self._keep_gone_locked(send.record, send.attempt, send.sent, send.kind)
        gone = self._possibly_there.get(send.record, {})
        before = [text for attempt, text in gone.items() if attempt < send.attempt]
        again = send_again_rule(send.state, send.kind, send.answer)
        if again is not SendAgain.NO:
            incomplete = send.kind is None and send.reason == REASON_INCOMPLETE
            if incomplete or send.record in self._reported:
                again = SendAgain.NO
            elif gone:
                again = SendAgain.CONFIRM
        earlier = EARLIER_SENT if EARLIER_SENT in before else (before[0] if before else "")
        # The carry of the newest attempt that has one.
        carries = [s.carry for s in self._played_shots.values() if s.record == send.record]
        carry = next((c for c in reversed(carries) if c is not None), None)
        self._sends[send.record] = replace(send, again=again, earlier=earlier, carry_m=carry)

    def _keep_gone_locked(
        self, record: int, attempt: int, sent: bool, kind: SendKind | None
    ) -> None:
        """Remember an attempt that went or possibly went (the caller holds the lock)."""
        if sent or kind is SendKind.FAILED:
            gone = self._possibly_there.setdefault(record, {})
            gone[attempt] = EARLIER_SENT if sent else EARLIER_POSSIBLY

    def set_labels(self, number: int, labels: Labels) -> None:
        """The labels of record ``number`` changed. With the label "false trigger" or "bad
        capture", ``again`` of the record is ``NO``; without them it is the value of the rule
        again. A change of a send state gives a status."""
        with self._lock:
            if label_refusal(labels):
                self._reported.add(number)
            else:
                self._reported.discard(number)
            old = self._sends.get(number)
            if old is None or self._closed:
                return
            self._set_send_locked(old)
            if self._sends[number] == old:
                return
            snap = self._snapshot_locked()
        self._emit_status(snap)

    def _finish_locked(self, entry: _Pending, result: SendResult) -> SendEvent:
        """The outcome of a submitted shot (the caller holds the lock and took the entry of the
        token): the send state of its record, and the event."""
        number = entry.attempt.number
        reason = _result_reason(result)
        answer = _result_answer(result)
        if entry.record is not None:
            last = self._sends.get(entry.record)
            if last is None or last.attempt <= number:
                state = RecordSendState.SENT if result.sent else RecordSendState.NOT_SENT
                self._set_send_locked(
                    RecordSend(
                        entry.record,
                        state,
                        number,
                        kind=result.kind,
                        reason=reason,
                        answer=answer,
                        notes=entry.notes,
                        shot=entry.shot,
                    )
                )
            elif result.sent or result.kind is SendKind.FAILED:
                # A late outcome of an older attempt: the newer state stays, but OpenGolfSim has
                # the shot or possibly has it.
                self._keep_gone_locked(entry.record, number, result.sent, result.kind)
                self._set_send_locked(last)
        return SendEvent(
            entry.record,
            OUTCOME_SENT if result.sent else OUTCOME_NOT_SENT,
            result_kind(result),
            number,
            reason=reason,
            answer=answer,
            notes=entry.notes,
            values=entry.shot,
            file=entry.attempt.file,
            host=entry.host,
            port=entry.port,
            played=entry.played,
        )

    def send_test_shot(self, shot: OpenGolfSimShot | ShotResult) -> bool:
        """Send a standalone test shot without creating or modifying records.

        The test shot is a real shot for OpenGolfSim: it goes into the session of the
        simulator. The rule of the values does not apply to it. The hold of a played session
        (``set_played``) does not apply either: the user selects this one shot, and its values
        are fixed values, not those of a synthetic record.

        ``on_send`` gets one event with ``record`` None for its outcome. With the output off
        there is no attempt, and no event."""
        if isinstance(shot, ShotResult):
            payload = shot.to_opengolfsim()
        elif isinstance(shot, OpenGolfSimShot):
            payload = shot
        else:
            raise TypeError("shot must be OpenGolfSimShot or ShotResult")

        with self._lock:
            if self._closed:
                return False
            self._test_count += 1
            pending = self._pending_locked(payload, None, (), test_number=self._test_count)
            if not self._config.enabled or self._output is None:
                self._last_error = "OpenGolfSim output is disabled."
                self._text = self._last_error
                self._last_test_shot = pending.outcome(
                    SendResult(SendKind.NOT_SENT, "not sent: output is disabled")
                )
                snap = self._snapshot_locked()
                out = None
            else:
                out = self._output
                token = self._add_pending_locked(pending)
                snap = None
        if snap is not None:
            self._emit_status(snap)
            self._emit_message("warning", snap.text)
            return False
        assert out is not None
        try:
            out.submit(payload, token=token)
            return True
        except Exception as exc:
            result = SendResult(SendKind.NOT_SENT, f"not queued: {exc}")
            with self._lock:
                if self._pending_records.pop(token, None) is None:
                    return False  # it has its outcome (``close`` from another thread)
                self._played_shots.pop(token, None)
                self._last_test_shot = pending.outcome(result)
                event = self._finish_locked(pending, result)
            msg = f"OpenGolfSim test shot not queued: {exc}"
            self._record_error(msg)
            self._emit_send(event)
            self._emit_message("warning", msg)
            return False

    def set_device_status(self, decision: DeviceDecision) -> None:
        """The device status of now, the result of the rule of docs/opengolfsim-output.md,
        section 10.

        The bridge keeps the decision, also while the output is off. The status goes to a
        persistent output (which sends it only when it changes), and a new persistent output
        starts with it, or with "busy" when no status is known. A change of only the reason
        gives a new status of the bridge and no message to OpenGolfSim. A decision that is equal
        to the last one does nothing, and nothing occurs after ``close``."""
        with self._lock:
            if self._closed or self._closing or decision == self._device:
                return
            self._device = decision
            out = self._output if self._config.persistent else None
            snap = self._snapshot_locked()
        if out is not None and decision.status is not None:
            out.set_device_status(cast(DeviceState, decision.status))
        self._emit_status(snap)

    def set_played(self, played: bool) -> None:
        """The session is a played session: it has the synthetic mark (issue #425,
        docs/opengolfsim-output.md, section 13).

        While ``played`` is True and ``OpenGolfSimConfig.send_played`` is False, the output
        holds each record back that it would send: the record gets the state "not sent" with
        ``REASON_PLAYED``, and no shot goes to the output. ``OpenGolfSimSnapshot.played_held``
        is True from the time when the output is on, also before the first record. One warning
        message (``PLAYED_WARNING``) comes for the session, at that time. A held record does not
        go by itself after the permission. ``configure`` keeps the played state. The test shot
        is not held."""
        with self._lock:
            if self._closed or self._closing:
                return
            held = self._held_locked()
            self._played = bool(played)
            snap = self._snapshot_locked() if self._held_locked() != held else None
        if snap is not None:
            self._emit_status(snap)
        self._warn_played()

    def _warn_played(self) -> None:
        """One warning for the session when the bridge holds its records back."""
        with self._lock:
            if self._closing or self._played_warned or not self._held_locked():
                return
            self._played_warned = True
        self._emit_message("warning", PLAYED_WARNING)

    def flush(self, timeout_s: float = 2.0) -> bool:
        with self._lock:
            out = self._output
        return True if out is None else out.flush(timeout_s)

    def close(self, timeout_s: float = CLOSE_WAIT_S) -> bool:
        """Stop the output (the app end). Waits at most ``timeout_s`` for the worker thread;
        True if it ended (the worker is a daemon thread: it ends by itself in any case).

        Each shot that has no outcome gets one here (issue #243). The output stops first and
        the bridge still takes the outcomes of its shots: a shot in the queue is not sent
        ("output closed"), the shot on its way gets its true outcome if the worker ends in
        ``timeout_s``. A shot that has no outcome after that gets the text that it has no
        outcome: the bridge does not know if OpenGolfSim got it. After ``close``, each status
        of the output is ignored.

        During the wait for the worker (without the lock), ``configure`` and the start of an
        output do nothing, as after ``close``. If the stop of the output raises, the bridge
        ends closed all the same: the exception is not raised, it is a warning message, and
        the result is False."""
        with self._lock:
            if self._closed or self._closing:
                return True
            self._closing = True  # only the outcomes of the shots are taken from now on
            out = self._output
        failure: str | None = None
        try:
            stopped = True if out is None else out.close(timeout_s)
        except Exception as exc:
            # The bridge ends closed in each case (the state below): a ``close`` that stays
            # in ``_closing`` ignores each later status and each later ``close``.
            log.exception("opengolfsim: the stop of the output failed")
            stopped = False
            failure = f"OpenGolfSim output did not stop: {exc}."
        with self._lock:
            self._closed = True
            self._generation += 1  # each later status of the output is ignored
            self._output = None
            left = list(self._pending_records.values())
            self._pending_records.clear()
            text = f"no outcome: the send did not end before the output closed ({timeout_s:g} s)"
            texts: list[str] = []
            events: list[SendEvent] = []
            for entry in left:
                rec = entry.record
                name = "" if rec is None else f" {_record_name(rec, entry.attempt.number)}"
                prefix = f"OpenGolfSim{name}"
                result = SendResult(SendKind.FAILED, text)  # possibly in OpenGolfSim
                events.append(self._finish_locked(entry, result))
                if rec is None:
                    self._last_test_shot = entry.outcome(result)
                texts.append(
                    f"{prefix}: {text}. FlopShot does not know if OpenGolfSim got this shot."
                )
            if failure is not None:
                texts.insert(0, failure)
            if texts:
                self._last_error = texts[-1]
            self._connected = False
            self._state = "closed"
            self._text = "OpenGolfSim output closed."
            snap = self._snapshot_locked()
        self._emit_status(snap)
        for event in events:
            self._emit_send(event)
        for line in texts:
            self._emit_message("warning", line)
        return stopped

    def _coerce_result(
        self,
        raw: ShotResult | Mapping[str, Any],
        record_number: int,
        cfg: OpenGolfSimConfig,
    ) -> ShotDecision:
        if isinstance(raw, ShotResult):
            problem = check_result(raw)
            return problem if problem is not None else ShotDecision(raw, notes=raw.notes)
        if isinstance(raw, Mapping):
            # An analyzer result object: each origin (it is the analysis of this app).
            rules = cfg.value_rules()
            rules = ValueRules(
                allow_estimated=rules.allow_estimated,
                origins=None,
                hla_if_none=rules.hla_if_none,
                spin_if_none=rules.spin_if_none,
                spin_default_rpm=rules.spin_default_rpm,
            )
            return decide_shot(raw, rules, record_number=record_number, analysis_file=None)
        return ShotDecision(None, reason="the analysis gave no shot result", refusal="type")

    def _submit_result(
        self,
        result: ShotResult,
        record_number: int,
        check_notes: tuple[str, ...] = (),
        attempt: _Attempt = _Attempt(),
    ) -> bool:
        problem = check_result(result)
        if problem is not None:
            self._report_not_sent(
                record_number, live_reason(problem), "warning", attempt, notes=check_notes
            )
            return False
        payload = result.to_opengolfsim()
        notes = (*result.notes, *check_notes)

        with self._lock:
            if self._closed or self._closing or not self._config.enabled or self._output is None:
                return False
            if not self._may_begin_locked(record_number, attempt):
                return False
            held = self._held_locked()
            if not held:
                entry = self._pending_locked(payload, record_number, notes, attempt)
                token = self._add_pending_locked(entry)
                self._set_send_locked(
                    RecordSend(
                        record_number,
                        RecordSendState.PENDING,
                        attempt.number,
                        notes=notes,
                        shot=payload,
                    )
                )
                out = self._output
                snap = self._snapshot_locked()
        if held:
            # The one warning of the session told it; a user action gets its own answer.
            self._report_not_sent(
                record_number,
                REASON_PLAYED,
                "warning" if attempt.by_user else None,
                attempt,
                notes=notes,
                shot=payload,
            )
            return False

        self._emit_status(snap)  # before the outcome, which can come from the worker at once
        try:
            out.submit(payload, token=token)
        except Exception as exc:
            with self._lock:
                if self._pending_records.pop(token, None) is None:
                    return False  # it has its outcome (``close`` from another thread)
                self._played_shots.pop(token, None)
                event = self._finish_locked(
                    entry, SendResult(SendKind.NOT_SENT, f"not queued: {exc}")
                )
            name = _record_name(record_number, attempt.number)
            msg = f"OpenGolfSim send failed for {name}: {exc}"
            self._record_error(msg)
            self._emit_send(event)
            self._emit_message("warning", msg)
            return False
        return True

    def _pending_locked(
        self,
        shot: OpenGolfSimShot,
        record: int | None,
        notes: tuple[str, ...],
        attempt: _Attempt = _Attempt(),
        *,
        test_number: int = 0,
    ) -> _Pending:
        c = self._config
        return _Pending(
            shot, record, notes, test_number, attempt, c.host, c.port, played=self._played
        )

    def _add_pending_locked(self, pending: _Pending) -> int:
        """A new token for the shot ``pending`` (the caller holds the lock). The entry exists
        before ``submit``: an outcome that comes at once finds it."""
        self._next_token += 1
        self._pending_records[self._next_token] = pending
        # Already now: the result can come before the outcome.
        self._played_shots[self._next_token] = _Played(
            _shot_key(pending.shot.to_payload()["shot"]), pending.record
        )
        return self._next_token

    def _record_error(self, text: str) -> None:
        with self._lock:
            self._state = "error"
            self._text = text
            self._last_error = text
            snap = self._snapshot_locked()
        self._emit_status(snap)

    def _handle_output_status(self, text: str, generation: int | None = None) -> None:
        level: MessageLevel | None = None
        emit_msg = text
        with self._lock:
            if (
                self._closed
                or self._closing
                or (generation is not None and generation != self._generation)
            ):
                return  # a status of a retired output, or of an output that closes
            if text == "connected":
                # One message for each change of the connection state (the output reports
                # only changes; the bridge does not repeat a state either).
                changed = not self._connected
                self._connected = True
                self._link = LinkState.CONNECTED
                self._state = "connected"
                self._text = f"OpenGolfSim connected ({self._config.host}:{self._config.port})."
                level = "info" if changed else None
                emit_msg = self._text
            elif text.startswith("disconnected"):
                changed = self._connected or self._state != "disconnected"
                self._connected = False
                self._link = LinkState.DISCONNECTED
                self._state = "disconnected"
                self._text = f"OpenGolfSim {text}."
                self._last_error = self._text
                level = "warning" if changed else None
                emit_msg = self._text
            elif text == "closed":
                self._connected = False
                self._state = "closed"
                self._text = "OpenGolfSim output closed."
            else:
                self._text = f"OpenGolfSim: {text}."
            snap = self._snapshot_locked()
        self._emit_status(snap)
        if level is not None:
            self._emit_message(level, emit_msg)

    def _handle_shot_status(self, token: object, result: SendResult, generation: int) -> None:
        """The one outcome of the shot ``token`` (``on_shot_status`` of the output).

        The token gives the record and the attempt (not the place in a list): each attempt gets
        exactly one outcome. The outcome of a shot of a retired output (after ``configure``)
        gives its message, its event and the send state of its record; it does not change the
        connection state and the text of the bridge.

        A sent shot becomes ``last_sent_shot`` (its payload and its notes, from the pending
        entry of its token); each outcome of a test shot becomes ``last_test_shot``."""
        with self._lock:
            if self._closed or not isinstance(token, int):
                return
            entry = self._pending_records.pop(token, None)
            if entry is None:
                return
            if result.kind in _NEVER_PLAYED:
                self._played_shots.pop(token, None)
            rec, notes = entry.record, entry.notes
            name = "" if rec is None else f" {_record_name(rec, entry.attempt.number)}"
            prefix = f"OpenGolfSim{name}"
            event = self._finish_locked(entry, result)
            current = generation == self._generation
            text = result.text
            if current:
                self._link_after_shot_locked(result.kind)
                if rec is None:
                    self._last_test_shot = entry.outcome(result)
            level: MessageLevel
            if result.kind is SendKind.SENT:
                # The notes of the shot go into the text and the message.
                tail = "".join(f"; {note}" for note in notes)
                msg = f"{prefix}: {text}{tail}."
                level = "info"
                if current:
                    self._connected = True if self._config.persistent else self._connected
                    self._state = "sent"
                    self._notes = notes
                    self._last_sent_shot = entry.outcome(result)
                    if rec is not None:
                        self._last_sent_record = rec
                    self._text = msg
            elif result.kind is SendKind.DROPPED:
                msg = f"{prefix}: {text} (not sent)."
                level = "warning"
                if current:
                    self._text = msg
            else:
                msg = f"{prefix}: {text}."
                # A shot that is not written because the user turned the output off or
                # changed it: information, not a fault.
                level = "info" if result.kind is SendKind.CLOSED else "warning"
                if current:
                    no_connection = result.kind in (SendKind.NOT_SENT, SendKind.CLOSED)
                    if no_connection and self._config.persistent:
                        self._connected = False
                    self._state = "error"
                    self._text = msg
                    self._last_error = msg
            snap = self._snapshot_locked() if current or rec is not None else None
        if snap is not None:
            self._emit_status(snap)
        self._emit_send(event)
        self._emit_message(level, msg)

    def _link_after_shot_locked(self, kind: SendKind) -> None:
        """What the outcome of a shot tells about the connection (the caller holds the lock).

        In persistent mode the output reports the connection itself: only a shot that found no
        connection changes the state here. In per-shot mode the last send that made a connection
        attempt gives it. A shot that the output closed or dropped made no attempt."""
        if kind is SendKind.NOT_SENT:
            self._link = LinkState.DISCONNECTED
        elif not self._config.persistent and kind in (
            SendKind.SENT,
            SendKind.REFUSED,
            SendKind.FAILED,
        ):
            self._link = LinkState.CONNECTED

    def _handle_output_event(self, event: dict[str, object], generation: int | None = None) -> None:
        if event.get("type") != "result":
            return
        data = event.get("data")
        result = data.get("result") if isinstance(data, Mapping) else None
        if not isinstance(result, Mapping):
            return
        with self._lock:
            if self._closed or (generation is not None and generation != self._generation):
                return
            self._last_result = dict(result)
            shots = self._shots_of_result_locked(data)
            record = shots[0].record if shots else None
            self._last_result_record = record
            carry = _carry_m(result)
            if record is not None and carry is not None:
                # The attempts with these values are equal: the newest one has the carry too.
                for shot in shots:
                    shot.carry = carry
                if record in self._sends:
                    self._set_send_locked(self._sends[record])
            snap = self._snapshot_locked()
        self._emit_status(snap)

    def _shots_of_result_locked(self, data: Mapping[str, Any]) -> list[_Played]:
        """The shots (the attempts of one record) that a ``result`` can belong to, the oldest
        first (the caller holds the lock). Empty when the record is not proved
        (docs/opengolfsim-output.md, section 2.1).

        The message has no identifier. The proof is ``data["shot"]``: the values with which
        OpenGolfSim calculated the result. They must be the values of a shot of this session, of
        one record only. Each sent shot takes one result: one more result with the same values
        is not of a shot that the app sent. The sequence and the time prove nothing."""
        key = _shot_key(data.get("shot"))
        if key is None:
            return []
        same = [shot for shot in self._played_shots.values() if shot.key == key]
        waiting = [shot for shot in same if not shot.answered]
        if not waiting or len({shot.record for shot in same}) != 1:
            return []
        waiting[0].answered = True
        return same
