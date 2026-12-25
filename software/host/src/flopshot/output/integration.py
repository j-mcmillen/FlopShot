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
"""

from __future__ import annotations

import json
import logging
import math
import numbers
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from flopshot.output.opengolfsim import (
    DEFAULT_HOST,
    DEFAULT_MAX_QUEUE,
    DEFAULT_PORT,
    DEVICE_BUSY,
    DEVICE_READY,
    OpenGolfSimOutput,
    OpenGolfSimShot,
    SendKind,
    SendResult,
    validate_endpoint,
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
from flopshot.storage.model import MissedRecord, ShotRecord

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

#: The capture checks that tell if a camera saw the ball in flight (``practice_swing_reason``).
BALL_SEEN_CHECKS = ("ball_seen_a", "ball_seen_b")
#: The quality flags of a result that does not show a moved ball with certainty.
NO_MOVED_BALL_FLAGS = ("one_camera", "few_ball_images")

MessageLevel = Literal["info", "warning", "error"]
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
    return decide_shot(
        data, rules or ValueRules(), record_number=record_number, analysis_file=ANALYSIS_FILENAME
    )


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


def is_eligible_record(record: object, *, allow_manual: bool = False) -> tuple[bool, str]:
    """Check whether a completed record may be sent to OpenGolfSim.

    The capture checks (``checks``) are not a gate: refer to ``failed_capture_checks``."""
    if isinstance(record, MissedRecord):
        return False, "missed record"
    if not isinstance(record, ShotRecord):
        return False, "not a shot record"
    if record.controller_record is None:
        return False, "incomplete controller record"
    if record.labels.false_trigger:
        return False, "false trigger"
    if record.labels.bad_capture:
        return False, "bad capture"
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
class _Pending:
    """A submitted shot that has no outcome yet (``OpenGolfSimBridge._pending_records``)."""

    shot: OpenGolfSimShot
    record: int | None
    notes: tuple[str, ...]
    test_number: int = 0

    def outcome(self, result: SendResult) -> OpenGolfSimShotOutcome:
        return OpenGolfSimShotOutcome(self.shot, self.record, self.notes, result, self.test_number)


class OpenGolfSimBridge:
    """Record consumer and lifecycle bridge for OpenGolfSim output (issue #59).

    May be passed directly as a ``CaptureApp`` record consumer or managed by
    ``CaptureApp`` when ``OpenGolfSimConfig`` is enabled.

    The non-blocking rule (docs/opengolfsim-output.md, section 5): the core thread calls
    ``configure``, ``__call__``, ``on_analysis_written``, ``send_test_shot``, ``on_tee_gate``,
    ``snapshot`` and ``close``. None of them waits on the network or on the worker thread,
    except ``close`` (the app end): it waits at most ``CLOSE_WAIT_S``, and each shot that has
    no outcome gets one (issue #243). ``configure`` retires
    the old output without a wait: its daemon worker ends by itself, and the bridge ignores
    each later status of it (a generation number), except the outcome of a shot: it gives its
    message (each record gets exactly one outcome that the user sees).

    Each submitted shot has a token (``OpenGolfSimOutput.submit``); the outcome of a shot
    (sent, no acknowledgement, failed, dropped because the queue is full) names its token, and
    the bridge finds the record by the token.
    """

    def __init__(
        self,
        config: OpenGolfSimConfig | None = None,
        *,
        analyzer: ShotAnalyzer | None = None,
        on_status: Callable[[OpenGolfSimSnapshot], None] | None = None,
        on_message: Callable[[MessageLevel, str], None] | None = None,
        output_factory: OutputFactory | None = None,
    ) -> None:
        self._config = config or OpenGolfSimConfig()
        self._analyzer = analyzer
        self._on_status = on_status
        self._on_message = on_message
        self._output_factory: OutputFactory = output_factory or OpenGolfSimOutput
        self._lock = threading.Lock()
        #: Makes each retire-and-start sequence of ``configure`` one step (two threads that
        #: call ``configure`` together). No network wait is made while it is held.
        self._config_lock = threading.RLock()
        self._output: OpenGolfSimOutput | None = None
        self._closed = False
        #: ``close`` runs: the output stops and the bridge takes only the outcomes of the shots.
        self._closing = False
        self._sent_records: set[int] = set()
        self._connected = False
        self._state = "disabled" if not self._config.enabled else "starting"
        self._text = "OpenGolfSim output is off." if not self._config.enabled else "Starting..."
        self._last_error: str | None = None
        self._last_sent_record: int | None = None
        self._last_result: dict[str, Any] | None = None
        #: Each submitted shot that has no outcome yet, by the token of the shot
        #: (``OpenGolfSimOutput.submit``): its payload, its record (None: a test shot), its
        #: notes and its test number. The token is unique across outputs: a late outcome of a
        #: retired output finds its record.
        self._pending_records: dict[int, _Pending] = {}
        self._next_token = 0
        self._test_count = 0
        self._last_sent_shot: OpenGolfSimShotOutcome | None = None
        self._last_test_shot: OpenGolfSimShotOutcome | None = None
        #: The records whose outcome was reported as "not sent" (one report for each record).
        self._refused_records: set[int] = set()
        self._notes: tuple[str, ...] = ()
        self._last_refusal: str | None = None
        #: The number of the current output; a status of an older output is ignored.
        self._generation = 0

        if self._config.enabled:
            self._start_output(self._config)

    @property
    def config(self) -> OpenGolfSimConfig:
        with self._lock:
            return self._config

    def snapshot(self) -> OpenGolfSimSnapshot:
        with self._lock:
            return self._snapshot_locked()

    def _snapshot_locked(self) -> OpenGolfSimSnapshot:
        c = self._config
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

    def _start_output(self, cfg: OpenGolfSimConfig) -> None:
        with self._config_lock:
            self._start_output_locked(cfg)

    def _start_output_locked(self, cfg: OpenGolfSimConfig) -> None:
        with self._lock:
            if self._closed or self._closing:
                return  # no output starts during the close or after it
            self._generation += 1
            gen = self._generation
        out = self._output_factory(
            cfg.host,
            cfg.port,
            timeout_s=cfg.timeout_s,
            persistent=cfg.persistent,
            max_queue=cfg.max_queue,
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
        if retired:
            out.close(0.0)
            return
        with self._lock:
            self._connected = False
            self._state = "connecting"
            self._text = f"OpenGolfSim {cfg.host}:{cfg.port}: connecting..."
            snap = self._snapshot_locked()
        self._emit_status(snap)
        if cfg.persistent:
            out.start()

    def configure(self, config: OpenGolfSimConfig) -> None:
        """Apply new configuration, restarting or stopping the output client.

        The retire-and-start sequence is one step (``_config_lock``): a second ``configure``
        from another thread waits for it. No step of it waits on the network."""
        with self._config_lock:
            self._configure(config)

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
            self._config = config
            if same_endpoint:
                return
            old_output, self._output = self._output, None
            # Each later status of the old output is ignored, except the outcome of a shot
            # (``_handle_shot_status``: a message only).
            self._generation += 1
            if not config.enabled:
                self._connected = False
                self._state = "disabled"
                self._text = "OpenGolfSim output is off."
                snap = self._snapshot_locked()
            else:
                restart = True
                snap = None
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
            done = isinstance(record, ShotRecord) and self._decided(record.number)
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
        self._deliver(decision, record)

    def on_analysis_written(self, record: ShotRecord, record_folder: Path) -> bool:
        """Send shot data from ``analysis.json`` after it is written to disk."""
        with self._lock:
            if self._closed or not self._config.enabled:
                return False
            if self._decided(record.number):
                return False
            cfg = self._config
        if not self._eligible(record, cfg):
            return False
        decision = load_live_analysis(record_folder, cfg.value_rules(), record_number=record.number)
        return self._deliver(decision, record)

    def _decided(self, number: int) -> bool:
        """The record was sent or reported as not sent (the caller holds the lock)."""
        return number in self._sent_records or number in self._refused_records

    def _eligible(self, record: ShotRecord | MissedRecord, cfg: OpenGolfSimConfig) -> bool:
        """``is_eligible_record``; a reason that is not in ``QUIET_REASONS`` is reported."""
        ok, reason = is_eligible_record(record, allow_manual=cfg.send_manual)
        if ok:
            return True
        number = getattr(record, "number", None)
        log.debug("opengolfsim: skip record %s (%s)", number, reason)
        if reason not in QUIET_REASONS and isinstance(record, ShotRecord):
            self._report_not_sent(record.number, reason, "warning", _check_notes(record))
        return False

    def _deliver(self, decision: ShotDecision, record: ShotRecord) -> bool:
        """Send the shot, or report the reason: a refusal of the rule of the values, then the
        practice swing rule. The two texts name the failed capture checks."""
        record_number = record.number
        check_notes = _check_notes(record)
        if decision.debug_notes:
            log.debug("opengolfsim: record %s: %s", record_number, "; ".join(decision.debug_notes))
        if decision.result is None:
            level: MessageLevel = "info" if decision.refusal == "no file" else "warning"
            self._report_not_sent(record_number, live_reason(decision), level, check_notes)
            return False
        practice_swing = practice_swing_reason(record, decision)
        if practice_swing is not None:
            self._report_not_sent(record_number, practice_swing, "warning", check_notes)
            return False
        return self._submit_result(decision.result, record_number, check_notes)

    def _report_not_sent(
        self,
        record_number: int,
        reason: str,
        level: MessageLevel,
        check_notes: tuple[str, ...] = (),
    ) -> None:
        """One status text and one message for a shot record that is not sent: the reason, then
        ``check_notes`` (the note of the failed capture checks)."""
        text = f"OpenGolfSim record {record_number} not sent: {'; '.join((reason, *check_notes))}."
        with self._lock:
            if self._decided(record_number):
                return
            self._refused_records.add(record_number)
            self._state = "skipped"
            self._text = text
            self._last_refusal = text
            snap = self._snapshot_locked()
        self._emit_status(snap)
        self._emit_message(level, text)

    def send_test_shot(self, shot: OpenGolfSimShot | ShotResult) -> bool:
        """Send a standalone test shot without creating or modifying records.

        The test shot is a real shot for OpenGolfSim: it goes into the session of the
        simulator. The rule of the values does not apply to it."""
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
            pending = _Pending(payload, None, (), self._test_count)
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
            with self._lock:
                self._pending_records.pop(token, None)
                self._last_test_shot = pending.outcome(
                    SendResult(SendKind.NOT_SENT, f"not queued: {exc}")
                )
            msg = f"OpenGolfSim test shot not queued: {exc}"
            self._record_error(msg)
            self._emit_message("warning", msg)
            return False

    def on_tee_gate(self, gate: str | None) -> None:
        """Update OpenGolfSim device ready/busy state from the ball gate."""
        with self._lock:
            out = self._output
            if self._closed or out is None or not self._config.persistent:
                return
        if gate == "open":
            out.set_device_status(DEVICE_READY)
        elif gate == "closed":
            out.set_device_status(DEVICE_BUSY)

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
            for entry in left:
                rec = entry.record
                prefix = f"OpenGolfSim record {rec}" if rec is not None else "OpenGolfSim"
                if rec is None:
                    self._last_test_shot = entry.outcome(SendResult(SendKind.FAILED, text))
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
        self, result: ShotResult, record_number: int, check_notes: tuple[str, ...] = ()
    ) -> bool:
        problem = check_result(result)
        if problem is not None:
            self._report_not_sent(record_number, live_reason(problem), "warning", check_notes)
            return False
        payload = result.to_opengolfsim()

        with self._lock:
            if self._closed or not self._config.enabled or self._output is None:
                return False
            if record_number in self._sent_records:
                return False
            self._sent_records.add(record_number)
            notes = (*result.notes, *check_notes)
            token = self._add_pending_locked(_Pending(payload, record_number, notes))
            out = self._output

        try:
            out.submit(payload, token=token)
        except Exception as exc:
            with self._lock:
                self._sent_records.discard(record_number)
                self._pending_records.pop(token, None)
            msg = f"OpenGolfSim send failed for record {record_number}: {exc}"
            self._record_error(msg)
            self._emit_message("warning", msg)
            return False
        return True

    def _add_pending_locked(self, pending: _Pending) -> int:
        """A new token for the shot ``pending`` (the caller holds the lock). The entry exists
        before ``submit``: an outcome that comes at once finds it."""
        self._next_token += 1
        self._pending_records[self._next_token] = pending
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
                self._state = "connected"
                self._text = f"OpenGolfSim connected ({self._config.host}:{self._config.port})."
                level = "info" if changed else None
                emit_msg = self._text
            elif text.startswith("disconnected"):
                changed = self._connected or self._state != "disconnected"
                self._connected = False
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

        The token gives the record (not the place in a list): each record gets exactly one
        outcome. The outcome of a shot of a retired output (after ``configure``) gives its
        message only; it does not change the state of the bridge.

        A sent shot becomes ``last_sent_shot`` (its payload and its notes, from the pending
        entry of its token); each outcome of a test shot becomes ``last_test_shot``."""
        with self._lock:
            if self._closed or not isinstance(token, int):
                return
            entry = self._pending_records.pop(token, None)
            if entry is None:
                return
            rec, notes = entry.record, entry.notes
            prefix = f"OpenGolfSim record {rec}" if rec is not None else "OpenGolfSim"
            current = generation == self._generation
            text = result.text
            if current and rec is None:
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
            snap = self._snapshot_locked() if current else None
        if snap is not None:
            self._emit_status(snap)
        self._emit_message(level, msg)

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
            snap = self._snapshot_locked()
        self._emit_status(snap)
