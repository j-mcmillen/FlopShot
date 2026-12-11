"""Capture-record integration for OpenGolfSim shot output (issue #59).

Bridges completed ``ShotRecord`` / ``analysis.json`` shot results to
``OpenGolfSimOutput`` without modifying capture assembly or raw recording.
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

from flopshot.core.checks import is_real_shot
from flopshot.output.opengolfsim import (
    DEFAULT_HOST,
    DEFAULT_MAX_QUEUE,
    DEFAULT_PORT,
    DEVICE_BUSY,
    DEVICE_READY,
    OpenGolfSimOutput,
    OpenGolfSimShot,
    validate_endpoint,
)
from flopshot.storage.model import MissedRecord, ShotRecord

log = logging.getLogger(__name__)

MPS_PER_MPH = 0.44704
ANALYSIS_FILENAME = "analysis.json"
FORMAT_ANALYSIS = "flopshot-analysis"

MAX_TIMEOUT_S = 10.0
"""The longest ``OpenGolfSimConfig.timeout_s`` (connect, write, wait for the answer). A worker
that the bridge retires can run for about two such times in per-shot mode."""
CLOSE_WAIT_S = 0.5
"""The longest wait of ``OpenGolfSimBridge.close()`` (the app end) for the worker thread. The
persistent worker ends within about ``IO_SLICE_S`` (0.1 s)."""

MessageLevel = Literal["info", "warning", "error"]
ShotAnalyzer = Callable[[ShotRecord], "ShotResult | Mapping[str, Any] | None"]
OutputFactory = Callable[..., OpenGolfSimOutput]


def _check_real(value: object, name: str, *, non_negative: bool = False) -> float:
    if not isinstance(value, numbers.Real) or isinstance(value, bool):
        raise ValueError(f"{name} must be a number")
    num = float(value)
    if not math.isfinite(num):
        raise ValueError(f"{name} must be finite")
    if non_negative and num < 0:
        raise ValueError(f"{name} must not be negative")
    return num


@dataclass(frozen=True, slots=True)
class ShotResult:
    """FlopShot shot metrics in SI/RPM units before simulator conversion."""

    ball_speed_mps: float
    vla_deg: float
    hla_deg: float = 0.0
    spin_rate_rpm: float = 0.0
    spin_axis_deg: float = 0.0
    club_speed_mps: float | None = None
    record_number: int | None = None
    source: str = "live"
    analysis_file: str | None = None

    def __post_init__(self) -> None:
        _check_real(self.ball_speed_mps, "ball_speed_mps", non_negative=True)
        _check_real(self.vla_deg, "vla_deg")
        _check_real(self.hla_deg, "hla_deg")
        _check_real(self.spin_rate_rpm, "spin_rate_rpm", non_negative=True)
        _check_real(self.spin_axis_deg, "spin_axis_deg")
        if self.club_speed_mps is not None:
            _check_real(self.club_speed_mps, "club_speed_mps", non_negative=True)

    def to_opengolfsim(self) -> OpenGolfSimShot:
        """Convert SI shot data to OpenGolfSim imperial payload."""
        return OpenGolfSimShot(
            ball_speed_mph=float(self.ball_speed_mps) / MPS_PER_MPH,
            vertical_launch_angle_deg=float(self.vla_deg),
            horizontal_launch_angle_deg=float(self.hla_deg),
            spin_speed_rpm=float(self.spin_rate_rpm),
            spin_axis_deg=float(self.spin_axis_deg),
        )


def _extract_value(
    shot_obj: Mapping[str, Any],
    key: str,
    *,
    allowed_statuses: tuple[str, ...],
    non_negative: bool = False,
) -> tuple[float | None, str]:
    entry = shot_obj.get(key)
    if not isinstance(entry, Mapping):
        return None, "missing"
    status = entry.get("status")
    if status == "none":
        return None, "none"
    if status not in allowed_statuses:
        return None, str(status)
    raw_val = entry.get("value")
    if not isinstance(raw_val, numbers.Real) or isinstance(raw_val, bool):
        return None, "invalid"
    val = float(raw_val)
    if not math.isfinite(val) or (non_negative and val < 0):
        return None, "invalid"
    return val, str(status)


def shot_result_from_analysis(
    data: Mapping[str, Any],
    *,
    record_number: int | None = None,
    analysis_file: str | None = ANALYSIS_FILENAME,
    require_live: bool = True,
    allow_estimated: bool = False,
) -> ShotResult | None:
    """Build a ``ShotResult`` from an ``analysis.json`` object (format §12.9)."""
    if not isinstance(data, Mapping):
        return None
    if data.get("format") != FORMAT_ANALYSIS:
        return None
    fmt_ver = data.get("format_version")
    if isinstance(fmt_ver, bool) or fmt_ver != 1:
        return None
    origin = data.get("origin")
    if require_live and origin != "live":
        return None
    result_state = data.get("result")
    allowed_results = ("ok", "partial") if allow_estimated else ("ok",)
    if result_state not in allowed_results:
        return None
    shot_obj = data.get("shot")
    if not isinstance(shot_obj, Mapping):
        return None

    launch_statuses = ("measured", "estimated") if allow_estimated else ("measured",)
    optional_statuses = ("measured", "estimated")

    ball_speed, _ = _extract_value(
        shot_obj, "ball_speed_mps", allowed_statuses=launch_statuses, non_negative=True
    )
    vla, _ = _extract_value(shot_obj, "vla_deg", allowed_statuses=launch_statuses)
    if ball_speed is None or vla is None:
        return None

    hla, hla_status = _extract_value(shot_obj, "hla_deg", allowed_statuses=optional_statuses)
    spin_rate, spin_status = _extract_value(
        shot_obj, "spin_rate_rpm", allowed_statuses=optional_statuses, non_negative=True
    )
    spin_axis, axis_status = _extract_value(
        shot_obj, "spin_axis_deg", allowed_statuses=optional_statuses
    )
    club_speed, _ = _extract_value(
        shot_obj, "club_speed_mps", allowed_statuses=optional_statuses, non_negative=True
    )
    if "invalid" in (hla_status, spin_status, axis_status):
        return None

    rec_num = record_number
    if rec_num is None:
        raw_rec = data.get("record")
        if isinstance(raw_rec, int) and not isinstance(raw_rec, bool):
            rec_num = raw_rec

    return ShotResult(
        ball_speed_mps=ball_speed,
        vla_deg=vla,
        hla_deg=0.0 if hla is None else hla,
        spin_rate_rpm=0.0 if spin_rate is None else spin_rate,
        spin_axis_deg=0.0 if spin_axis is None else spin_axis,
        club_speed_mps=club_speed,
        record_number=rec_num,
        source=str(origin or "live"),
        analysis_file=analysis_file,
    )


def load_live_analysis_result(
    record_folder: Path,
    *,
    record_number: int | None = None,
    allow_estimated: bool = False,
) -> ShotResult | None:
    """Read ``analysis.json`` from a finished record folder if live and eligible."""
    path = Path(record_folder) / ANALYSIS_FILENAME
    try:
        raw = path.read_text(encoding="utf-8")
        data = json.loads(raw)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(data, Mapping):
        return None
    return shot_result_from_analysis(
        data,
        record_number=record_number,
        analysis_file=ANALYSIS_FILENAME,
        require_live=True,
        allow_estimated=allow_estimated,
    )


@dataclass(frozen=True, slots=True)
class OpenGolfSimConfig:
    """Configuration for the OpenGolfSim output integration."""

    enabled: bool = False
    host: str = DEFAULT_HOST
    port: int = DEFAULT_PORT
    timeout_s: float = 2.0
    persistent: bool = True
    send_manual: bool = False
    allow_estimated: bool = False
    max_queue: int = DEFAULT_MAX_QUEUE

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


@dataclass(frozen=True, slots=True)
class OpenGolfSimSnapshot:
    """Latest OpenGolfSim output status for core events and UI."""

    enabled: bool
    connected: bool
    host: str
    port: int
    state: str
    text: str
    last_error: str | None = None
    last_sent_record: int | None = None
    last_result: dict[str, Any] | None = None


def is_eligible_record(record: object, *, allow_manual: bool = False) -> tuple[bool, str]:
    """Check whether a completed record may be sent to OpenGolfSim."""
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
    checks = record.checks
    if not isinstance(checks, Mapping) or checks.get("verdict") != "pass":
        return False, "capture checks failed"
    if not is_real_shot(checks):
        return False, "ball not seen in both cameras"
    return True, ""


class OpenGolfSimBridge:
    """Record consumer and lifecycle bridge for OpenGolfSim output (issue #59).

    May be passed directly as a ``CaptureApp`` record consumer or managed by
    ``CaptureApp`` when ``OpenGolfSimConfig`` is enabled.

    The non-blocking rule (docs/opengolfsim-output.md, section 5): the core thread calls
    ``configure``, ``__call__``, ``on_analysis_written``, ``send_test_shot``, ``on_tee_gate``,
    ``snapshot`` and ``close``. None of them waits on the network or on the worker thread,
    except ``close`` (the app end): it waits at most ``CLOSE_WAIT_S``. ``configure`` retires
    the old output without a wait: its daemon worker ends by itself, and the bridge ignores
    each later status of it (a generation number).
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
        self._output: OpenGolfSimOutput | None = None
        self._closed = False
        self._sent_records: set[int] = set()
        self._connected = False
        self._state = "disabled" if not self._config.enabled else "starting"
        self._text = "OpenGolfSim output is off." if not self._config.enabled else "Starting..."
        self._last_error: str | None = None
        self._last_sent_record: int | None = None
        self._last_result: dict[str, Any] | None = None
        self._pending_records: list[int | None] = []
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
        with self._lock:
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
        )
        with self._lock:
            if gen != self._generation or self._closed:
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
        """Apply new configuration, restarting or stopping the output client."""
        old_output: OpenGolfSimOutput | None = None
        restart = False
        with self._lock:
            if self._closed:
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
            self._generation += 1  # each later status of the old output is ignored
            self._pending_records.clear()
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
            already_sent = isinstance(record, ShotRecord) and record.number in self._sent_records
        if already_sent:
            return

        ok, reason = is_eligible_record(record, allow_manual=cfg.send_manual)
        if not ok:
            log.debug("opengolfsim: skip record %s (%s)", getattr(record, "number", "?"), reason)
            return

        assert isinstance(record, ShotRecord)
        if analyzer is None:
            return
        try:
            raw = analyzer(record)
        except Exception as exc:
            msg = f"OpenGolfSim analysis failed for record {record.number}: {exc}"
            self._record_error(msg)
            self._emit_message("warning", msg)
            return
        if raw is None:
            return
        result = self._coerce_result(raw, record.number, cfg)
        if result is None:
            return
        self._submit_result(result, record.number)

    def on_analysis_written(self, record: ShotRecord, record_folder: Path) -> bool:
        """Send shot data from ``analysis.json`` after it is written to disk."""
        with self._lock:
            if self._closed or not self._config.enabled:
                return False
            if record.number in self._sent_records:
                return False
            cfg = self._config
        ok, _reason = is_eligible_record(record, allow_manual=cfg.send_manual)
        if not ok:
            return False
        result = load_live_analysis_result(
            record_folder,
            record_number=record.number,
            allow_estimated=cfg.allow_estimated,
        )
        if result is None:
            return False
        return self._submit_result(result, record.number)

    def send_test_shot(self, shot: OpenGolfSimShot | ShotResult) -> bool:
        """Send a standalone test shot without creating or modifying records."""
        if isinstance(shot, ShotResult):
            payload = shot.to_opengolfsim()
        elif isinstance(shot, OpenGolfSimShot):
            payload = shot
        else:
            raise TypeError("shot must be OpenGolfSimShot or ShotResult")

        with self._lock:
            if self._closed:
                return False
            if not self._config.enabled or self._output is None:
                self._last_error = "OpenGolfSim output is disabled."
                self._text = self._last_error
                snap = self._snapshot_locked()
                out = None
            else:
                out = self._output
                self._pending_records.append(None)
                snap = None
        if snap is not None:
            self._emit_status(snap)
            self._emit_message("warning", snap.text)
            return False
        assert out is not None
        try:
            out.submit(payload)
            return True
        except Exception as exc:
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
        True if it ended (the worker is a daemon thread: it ends by itself in any case)."""
        with self._lock:
            if self._closed:
                return True
            self._closed = True
            self._generation += 1  # each later status of the output is ignored
            out, self._output = self._output, None
            self._pending_records.clear()
            self._connected = False
            self._state = "closed"
            self._text = "OpenGolfSim output closed."
            snap = self._snapshot_locked()
        stopped = True if out is None else out.close(timeout_s)
        self._emit_status(snap)
        return stopped

    def _coerce_result(
        self,
        raw: ShotResult | Mapping[str, Any],
        record_number: int,
        cfg: OpenGolfSimConfig,
    ) -> ShotResult | None:
        if isinstance(raw, ShotResult):
            return raw
        if isinstance(raw, Mapping):
            return shot_result_from_analysis(
                raw,
                record_number=record_number,
                analysis_file=None,
                require_live=False,
                allow_estimated=cfg.allow_estimated,
            )
        return None

    def _submit_result(self, result: ShotResult, record_number: int) -> bool:
        try:
            payload = result.to_opengolfsim()
        except ValueError as exc:
            msg = f"OpenGolfSim skipped record {record_number}: {exc}"
            self._record_error(msg)
            self._emit_message("warning", msg)
            return False

        with self._lock:
            if self._closed or not self._config.enabled or self._output is None:
                return False
            if record_number in self._sent_records:
                return False
            self._sent_records.add(record_number)
            self._pending_records.append(record_number)
            out = self._output

        try:
            out.submit(payload)
        except Exception as exc:
            with self._lock:
                self._sent_records.discard(record_number)
                if record_number in self._pending_records:
                    self._pending_records.remove(record_number)
            msg = f"OpenGolfSim send failed for record {record_number}: {exc}"
            self._record_error(msg)
            self._emit_message("warning", msg)
            return False
        return True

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
            if self._closed or (generation is not None and generation != self._generation):
                return  # a status of a retired output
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
            elif text.startswith("sent"):
                self._connected = True if self._config.persistent else self._connected
                self._state = "sent"
                rec = self._pending_records.pop(0) if self._pending_records else None
                if rec is not None:
                    self._last_sent_record = rec
                    self._text = f"OpenGolfSim record {rec}: {text}."
                else:
                    self._text = f"OpenGolfSim: {text}."
                level = "info"
                emit_msg = self._text
            elif text.startswith("send failed"):
                if "(not sent)" in text and self._config.persistent:
                    self._connected = False
                self._state = "error"
                rec = self._pending_records.pop(0) if self._pending_records else None
                prefix = f"OpenGolfSim record {rec}" if rec is not None else "OpenGolfSim"
                self._text = f"{prefix}: {text}."
                self._last_error = self._text
                level = "warning"
                emit_msg = self._text
            elif text.startswith("send warning"):
                if self._pending_records:
                    self._pending_records.pop(0)
                self._text = f"OpenGolfSim: {text}."
                level = "warning"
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
