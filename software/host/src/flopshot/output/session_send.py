"""The command ``flopshot-opengolfsim-send``: send the shot data of a recorded session to
OpenGolfSim (shot record format, sections 12.2 and 12.9; docs/opengolfsim-output.md, section 8
"Send a recorded session").

    flopshot-opengolfsim-send <session folder> [--records 3-10] [--host H] [--port P]
                              [--timeout S] [--gap S] [--analyse] [--dry-run]
                              [--allow-estimated] [--missing-hla-as-zero] [--spin-if-none RPM]

This command is an explicit action of the user. It is not the live output. The live output of
the app (``OpenGolfSimBridge``) sends only ``analysis.json`` with ``origin`` ``"live"``
(section 12.9), and this command does not change that rule. This command sends the results of
the replay tool (``flopshot-analyse``, origin ``"replay"``) and of the other known origins only
when the user starts it.

The command keeps no record of what it sent. Each run sends each selected shot again: two runs
on the same records give each shot two times in OpenGolfSim.

For each shot record of the session (or of ``--records``):

- It reads the best result of the record (``flopshot.storage.results.best_result``, section
  12.2): the result with the highest ``analysis_version`` (compared as version numbers), then
  the highest ``run``. A file that it cannot read, a file of a later format and a file whose
  ``analysis_version`` is not a version number do not count; the line of the record tells it.
- It converts the result with the reader of the OpenGolfSim output
  (``flopshot.output.integration.shot_result_from_analysis`` with ``require_live=False``) and
  sends it with ``OpenGolfSimOutput.send_now`` (one connection for each shot). Between two
  sends it waits ``--gap`` seconds (``DEFAULT_GAP_S``): OpenGolfSim very probably cannot play
  shots that arrive together. The right gap is not measured on OpenGolfSim yet.
- If the connection fails (refused, timed out), the command does not try the next records:
  their lines tell "no connection". An answer of OpenGolfSim that refuses one shot does not
  stop the next records. An answer that is not understood (not JSON) tells that the shot
  arrived and that the user must look in OpenGolfSim before a new send.
- An error in the handling of one record gives a "not sent" line for that record. The next
  records and the summary follow.

It never sends:

- a missed-shot record, a record with the label false trigger or bad capture
  (``is_eligible_record`` of the OpenGolfSim output);
- a record whose trigger is not a shot trigger: only ``"radar"`` and ``"mic"`` are shot
  triggers (shot record format, section 4). A manual trigger (in each letter case), a record
  without a trigger and an unknown trigger word are never sent. This is stricter than the live
  output, which refuses only ``"manual"``;
- a result with ``result`` ``"failed"`` or with an ``origin`` that is not known.

The rule of the values. By default it sends a record only if the ball speed and the VLA are
``"measured"``, the HLA is ``"measured"``, and the spin rate has a value (``"measured"`` or
``"estimated"``: until Vision 8 the spin rate comes from the spin model and is always
``"estimated"``). ``--allow-estimated`` also sends an ``"estimated"`` ball speed, VLA and HLA,
and a result ``"partial"``. ``--missing-hla-as-zero`` sends a record without HLA (status
``"none"``) with HLA 0. ``--spin-if-none RPM`` sends that spin rate (0 to
``MAX_SPIN_IF_NONE_RPM``) for a record without spin rate. A spin axis with the status
``"none"`` is sent as 0 (pure back spin): that is the rule of the spin model (section 12.5).
A spin axis with another status that is not known is not sent.

The checks of the capture (``checks.verdict``, the ball in the two cameras, the controller
record) are a gate of the live output only. For a recorded session the analysis examined the
images, and the value status of the result is the gate. The line of the record shows the note.

``--analyse`` first does the analysis (``flopshot.analysis.cli.run_replay``, the code of
``flopshot-analyse``) for each selected shot record that has no result. That analysis takes the
session lock while it writes and writes result files, as ``flopshot-analyse`` does: it refuses
a session that an app has open. A send without ``--analyse`` (or with ``--analyse`` when each
selected shot record has a result) only reads: it does not take the session lock and it changes
no file of the session. ``--dry-run`` shows what the command would send and opens no
connection.

Exit status: 0 when each selected shot record was sent (or, with ``--dry-run``, would be sent),
1 when a selected shot record was not sent (its line tells why), when a send failed, when a shot
arrived but the answer of OpenGolfSim was not understood, or when a selected record number is
not in the session, 2 for a bad argument, 3 when the session cannot be used (not a session
folder, cannot be read, or in use for ``--analyse`` when a record needs the analysis). The
records that are never sent (missed shot, false trigger, bad capture, a trigger that is not a
shot trigger) do not change the exit status.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import math
import sys
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from flopshot.output.integration import (
    MPS_PER_MPH,
    ShotResult,
    is_eligible_record,
    shot_result_from_analysis,
)
from flopshot.output.opengolfsim import (
    DEFAULT_HOST,
    DEFAULT_PORT,
    OpenGolfSimOutput,
    OpenGolfSimShot,
    validate_endpoint,
)
from flopshot.storage import names
from flopshot.storage.model import ShotRecord
from flopshot.storage.reader import FormatError, RecordRef, read_session, read_shot
from flopshot.storage.results import ORIGINS, ResultFile, best_result

if TYPE_CHECKING:
    from flopshot.analysis.cli import RecordSelection

PROG = "flopshot-opengolfsim-send"

EXIT_OK = 0
EXIT_NOT_SENT = 1
EXIT_BAD_ARGUMENT = 2
EXIT_SESSION = 3

DEFAULT_GAP_S = 5.0
"""The default wait between two sent shots. Not measured on OpenGolfSim: a safe guess."""
MAX_GAP_S = 60.0
"""The longest wait between two sent shots that ``--gap`` accepts."""
MAX_SPIN_IF_NONE_RPM = 15_000.0
"""The largest spin rate that ``--spin-if-none`` accepts: more than the spin of a full swing
with a wedge (about 10000 rpm)."""

#: The outcome of one record.
SENT = "sent"
"""Sent to OpenGolfSim (with ``--dry-run``: would be sent)."""
NOT_SENT = "not sent"
"""A shot record that was not sent: the rule of the values, no result, a failed result, a
record that cannot be read, an error, or a send that failed. It gives the exit status 1."""
DELIVERED_UNCLEAR = "delivered, answer not understood"
"""The shot went to OpenGolfSim, but its answer was not understood: the shot can be in
OpenGolfSim. It gives the exit status 1."""
NEVER = "never sent"
"""A record that is never sent: a missed shot, a false trigger, a bad capture, a trigger that
is not a shot trigger. It does not change the exit status."""

#: The reasons of ``is_eligible_record`` (flopshot.output.integration, PR #171) that this
#: command depends on. ``test_opengolfsim_replay`` pins each text: a change of a text in the
#: OpenGolfSim output must fail that test, not change silently what this command sends.
REASON_MISSED = "missed record"
REASON_NOT_SHOT = "not a shot record"
REASON_INCOMPLETE = "incomplete controller record"
REASON_FALSE_TRIGGER = "false trigger"
REASON_BAD_CAPTURE = "bad capture"
REASON_MANUAL = "manual trigger"
REASON_CHECKS_FAILED = "capture checks failed"
REASON_NOT_SEEN = "ball not seen in both cameras"
#: The reasons of ``is_eligible_record`` that are a gate of the live output only: the capture
#: checks. ``is_eligible_record`` stops at the first reason, so the labels and the trigger after
#: it are examined here again. Each other reason refuses the record.
LIVE_ONLY_REASONS = (REASON_INCOMPLETE, REASON_CHECKS_FAILED, REASON_NOT_SEEN)

SHOT_TRIGGERS = ("radar", "mic")
"""The values of ``trigger`` that are a shot (shot record format, section 4: ``"radar"``,
``"mic"`` or ``"manual"``). Only a record with one of these values is sent."""
MANUAL_TRIGGER = "manual"

STATUS_MEASURED = "measured"
STATUS_ESTIMATED = "estimated"
STATUS_NONE = "none"


class SessionError(RuntimeError):
    """The command cannot use the session (the reason is in the text)."""


@dataclass(frozen=True, slots=True)
class SendRules:
    """What the command sends for each value status (see the module text)."""

    allow_estimated: bool = False
    missing_hla_as_zero: bool = False
    spin_if_none_rpm: float | None = None


@dataclass(slots=True)
class RecordLine:
    """The outcome of one record."""

    number: int
    outcome: str
    text: str
    shot: OpenGolfSimShot | None = None
    file: str | None = None


@dataclass(slots=True)
class SendSummary:
    """The result of a run on one session."""

    session: str
    dry_run: bool
    lines: list[RecordLine] = field(default_factory=list)
    #: The first selected record numbers that are not in the session (at most
    #: ``NOT_FOUND_NAMED``), and the count of all of them.
    not_found: list[int] = field(default_factory=list)
    not_found_count: int = 0

    def count(self, outcome: str) -> int:
        return sum(1 for line in self.lines if line.outcome == outcome)

    @property
    def exit_status(self) -> int:
        if self.count(NOT_SENT) or self.count(DELIVERED_UNCLEAR) or self.not_found_count:
            return EXIT_NOT_SENT
        return EXIT_OK

    def text(self) -> str:
        verb = "would be sent (dry run: no connection)" if self.dry_run else "sent"
        text = (
            f"Session {self.session}: {self.count(SENT)} {verb}, {self.count(NOT_SENT)} not "
            f"sent, {self.count(NEVER)} never sent (missed shot, false trigger, bad capture, or "
            "a trigger that is not a shot trigger)."
        )
        unclear = self.count(DELIVERED_UNCLEAR)
        if unclear:
            text += (
                f" {unclear} delivered with an answer of OpenGolfSim that is not understood: "
                "look in OpenGolfSim before you send them again."
            )
        if self.not_found:
            text += f" Not in the session: {', '.join(str(n) for n in self.not_found)}"
            more = self.not_found_count - len(self.not_found)
            text += f" and {more} more ({self.not_found_count} in all)." if more > 0 else "."
        return text


Progress = Callable[[str], None]


# ---------------------------------------------------------------- the current result


@dataclass(frozen=True, slots=True)
class CurrentResult:
    """The current result of a record (section 12.2) and the notes for the user."""

    file: ResultFile | None
    notes: tuple[str, ...] = ()
    #: True if a result file has a later ``format_version`` than this program can read.
    later_format: bool = False


def current_result(record_dir: Path) -> CurrentResult:
    """The best result of the record (``flopshot.storage.results.best_result``, section 12.2),
    with a note for each file that does not count."""
    best = best_result(record_dir)
    notes = [
        *(f"{f.path.name} cannot be read ({f.problem})" for f in best.unreadable),
        *(
            f"{f.path.name} is from a newer format that this program cannot read"
            for f in best.later_format
        ),
        *(
            f"{f.path.name} does not count: its analysis_version "
            f"{(f.data or {}).get('analysis_version')!r} is not a version number"
            for f in best.no_version
        ),
    ]
    return CurrentResult(best.file, tuple(notes), bool(best.later_format))


# ---------------------------------------------------------------- the rules


def record_trigger(record: ShotRecord) -> object:
    """The trigger of the record: ``trigger`` of ``shot.json``, else the one of the controller
    record (the same order as ``is_eligible_record``)."""
    if record.trigger is not None:
        return record.trigger
    if isinstance(record.controller_record, Mapping):
        return record.controller_record.get("trigger")
    return None


def _trigger_refusal(record: ShotRecord) -> str | None:
    """Why the trigger of the record is not a shot trigger, or None."""
    trigger = record_trigger(record)
    if trigger in SHOT_TRIGGERS:
        return None
    if isinstance(trigger, str) and trigger.strip().lower() == MANUAL_TRIGGER:
        return REASON_MANUAL if trigger == MANUAL_TRIGGER else f"{REASON_MANUAL} ({trigger!r})"
    shot = " or ".join(SHOT_TRIGGERS)
    if trigger is None:
        return f"no trigger in the record (only {shot} is a shot trigger)"
    return f"unknown trigger {trigger!r} (only {shot} is a shot trigger)"


def _record_gate(record: ShotRecord) -> tuple[str | None, str]:
    """``(reason, note)``: the reason why the record is never sent (None: it can be sent), and
    a note about a gate of the live output that does not apply to a recorded result."""
    ok, reason = is_eligible_record(record)
    if not ok and reason not in LIVE_ONLY_REASONS:
        return reason, ""
    # is_eligible_record stopped at a capture check (or passed): examine the labels and the
    # trigger here with the rule of this command.
    if record.labels.false_trigger:
        return REASON_FALSE_TRIGGER, ""
    if record.labels.bad_capture:
        return REASON_BAD_CAPTURE, ""
    refusal = _trigger_refusal(record)
    if refusal is not None:
        return refusal, ""
    if ok:
        return None, ""
    return None, f"capture checks: {reason} (a gate of the live output only)"


def _value(shot: Mapping[str, Any], key: str) -> tuple[Any, str]:
    entry = shot.get(key)
    if not isinstance(entry, Mapping):
        return None, "missing"
    return entry.get("value"), str(entry.get("status"))


def _good_number(raw: Any, *, non_negative: bool) -> bool:
    if not isinstance(raw, int | float) or isinstance(raw, bool):
        return False
    return math.isfinite(float(raw)) and not (non_negative and raw < 0)


#: The shot data keys that the command sends: the name for the user, and if the value must
#: not be negative.
_SENT_KEYS = (
    ("ball_speed_mps", "ball speed", True),
    ("vla_deg", "VLA", False),
    ("hla_deg", "HLA", False),
    ("spin_rate_rpm", "spin rate", True),
    ("spin_axis_deg", "spin axis", False),
)


def _refusal(data: Mapping[str, Any], rules: SendRules) -> str | None:
    """Why the rule of the values refuses the result, or None."""
    origin = data.get("origin")
    if origin not in ORIGINS:
        return f"the origin {origin!r} is not known (known: {', '.join(ORIGINS)})"
    state = data.get("result")
    if state == "failed":
        return f"the result is failed ({data.get('error') or 'no reason given'})"
    if state not in ("ok", "partial"):
        return f"the result is {state!r}, not ok or partial"
    shot = data.get("shot")
    if not isinstance(shot, Mapping):
        return "the result has no shot data"
    image_ok = (STATUS_MEASURED, STATUS_ESTIMATED) if rules.allow_estimated else (STATUS_MEASURED,)
    for key, name in (("ball_speed_mps", "ball speed"), ("vla_deg", "VLA")):
        _, status = _value(shot, key)
        if status not in image_ok:
            hint = " (give --allow-estimated to send it)" if status == STATUS_ESTIMATED else ""
            return f"the {name} is {status}{hint}"
    _, hla = _value(shot, "hla_deg")
    if hla == STATUS_NONE:
        if not rules.missing_hla_as_zero:
            return "the HLA is none (give --missing-hla-as-zero to send HLA 0)"
    elif hla not in image_ok:
        hint = " (give --allow-estimated to send it)" if hla == STATUS_ESTIMATED else ""
        return f"the HLA is {hla}{hint}"
    _, spin = _value(shot, "spin_rate_rpm")
    if spin == STATUS_NONE:
        if rules.spin_if_none_rpm is None:
            return "the spin rate is none (give --spin-if-none RPM to send a spin rate)"
    elif spin not in (STATUS_MEASURED, STATUS_ESTIMATED):
        return f"the spin rate is {spin}"
    _, axis = _value(shot, "spin_axis_deg")
    if axis not in (STATUS_MEASURED, STATUS_ESTIMATED, STATUS_NONE):
        return f"the spin axis is {axis} (only none is sent as 0)"
    for key, name, non_negative in _SENT_KEYS:
        raw, status = _value(shot, key)
        if status != STATUS_NONE and not _good_number(raw, non_negative=non_negative):
            return f"the {name} has no valid value ({raw!r})"
    if state == "partial" and not rules.allow_estimated:
        # The reader of the OpenGolfSim output sends a "partial" result only with
        # allow_estimated.
        return "the result is partial (give --allow-estimated to send it)"
    return None


def convert(
    data: Mapping[str, Any], *, record_number: int, file_name: str, rules: SendRules
) -> tuple[ShotResult | None, str]:
    """The ``ShotResult`` to send for a result object, or ``(None, reason)``. The rule of the
    values (see the module text) comes first; then the reader of the OpenGolfSim output
    converts the object."""
    refusal = _refusal(data, rules)
    if refusal is not None:
        return None, refusal
    result = shot_result_from_analysis(
        data,
        record_number=record_number,
        analysis_file=file_name,
        require_live=False,
        allow_estimated=rules.allow_estimated,
    )
    if result is None:
        # The rule of the values examined each condition of the reader that it knows.
        return None, "the reader of the OpenGolfSim output refused the file (reason not known)"
    _, spin = _value(data["shot"], "spin_rate_rpm")
    if spin == STATUS_NONE and rules.spin_if_none_rpm is not None:
        result = dataclasses.replace(result, spin_rate_rpm=float(rules.spin_if_none_rpm))
    return result, ""


def describe(data: Mapping[str, Any], shot: OpenGolfSimShot, rules: SendRules) -> str:
    """The values of one send in words: each value with the unit of OpenGolfSim and the status
    of the result file."""
    values = data["shot"]
    status = {k: _value(values, k)[1] for k in values if isinstance(values[k], Mapping)}
    mps = shot.ball_speed_mph * MPS_PER_MPH
    hla = status.get("hla_deg", STATUS_NONE)
    spin = status.get("spin_rate_rpm", STATUS_NONE)
    axis = status.get("spin_axis_deg", STATUS_NONE)
    hla_text = "none: sent as 0" if hla == STATUS_NONE else hla
    spin_text = "none: the value of --spin-if-none" if spin == STATUS_NONE else spin
    axis_text = "none: sent as 0, pure back spin" if axis == STATUS_NONE else axis
    return (
        f"ball speed {mps:.2f} m/s = {shot.ball_speed_mph:.1f} mph "
        f"({status.get('ball_speed_mps')}), "
        f"VLA {shot.vertical_launch_angle_deg:.2f} deg ({status.get('vla_deg')}), "
        f"HLA {shot.horizontal_launch_angle_deg:.2f} deg ({hla_text}), "
        f"spin {shot.spin_speed_rpm:.0f} rpm ({spin_text}), "
        f"spin axis {shot.spin_axis_deg:.1f} deg ({axis_text})"
    )


# ---------------------------------------------------------------- the run


@dataclass(slots=True)
class _Plan:
    ref: RecordRef
    line: RecordLine | None = None
    record: ShotRecord | None = None
    note: str = ""
    current: CurrentResult | None = None


def _error_text(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {exc}"


def _plan(ref: RecordRef) -> _Plan:
    """The gate of the record and its current result. An error gives a "not sent" line."""
    try:
        return _plan_unchecked(ref)
    except Exception as exc:  # one record must not stop the run
        text = f"not sent: an error in the handling of the record: {_error_text(exc)}"
        return _Plan(ref, RecordLine(ref.number, NOT_SENT, text))


def _plan_unchecked(ref: RecordRef) -> _Plan:
    if ref.kind != names.SHOT:
        return _Plan(ref, RecordLine(ref.number, NEVER, "missed-shot record: never sent"))
    try:
        record = read_shot(ref.path)
    except (OSError, FormatError, ValueError) as exc:
        return _Plan(ref, RecordLine(ref.number, NOT_SENT, f"the record cannot be read: {exc}"))
    reason, note = _record_gate(record)
    if reason is not None:
        return _Plan(ref, RecordLine(ref.number, NEVER, f"{reason}: never sent"))
    return _Plan(ref, None, record, note, current_result(ref.path))


def _needs_analysis(plan: _Plan) -> bool:
    """A shot record that can be sent and has no result file that counts."""
    c = plan.current
    return plan.line is None and c is not None and c.file is None and not c.later_format


def _analyse(folder: Path, numbers: frozenset[int], say: Progress) -> None:
    # Imported here: only --analyse runs the code of flopshot-analyse.
    from flopshot.analysis import cli as analysis_cli

    say(f"Analysis of {len(numbers)} record(s) without a result ({analysis_cli.PROG} code):")
    try:
        summary = analysis_cli.run_replay(
            folder, records=numbers, progress=lambda text: say(f"  {text}")
        )
    except analysis_cli.ReplayError as exc:
        raise SessionError(str(exc)) from exc
    say(f"  {summary.text()}")


def _check_host_name(host: str) -> None:
    """``ValueError`` for a host name that the socket cannot use. The socket gives a
    ``ValueError`` (or ``UnicodeError``) for it, and ``_send`` reads a ``ValueError`` of
    ``send_now`` as an answer of OpenGolfSim: thus the command refuses such a name first."""
    if any(c.isspace() or not c.isprintable() for c in host):
        raise ValueError(f"bad host {host!r}: a space or a control character")
    try:
        host.encode("idna")
    except UnicodeError as exc:
        raise ValueError(f"bad host {host!r}: {exc}") from exc


def run_send(
    folder: Path,
    *,
    records: RecordSelection | Iterable[int] | None = None,
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    timeout_s: float = 2.0,
    gap_s: float = DEFAULT_GAP_S,
    rules: SendRules | None = None,
    analyse: bool = False,
    dry_run: bool = False,
    progress: Progress | None = None,
    output_factory: Callable[..., OpenGolfSimOutput] = OpenGolfSimOutput,
    sleep: Callable[[float], None] = time.sleep,
) -> SendSummary:
    """Send the current results of the shot records of the session ``folder`` (see the module
    text). ``gap_s``: the wait between two sends (none after the last send, none in a dry run).
    ``SessionError`` if the session cannot be used; ``ValueError`` for a bad host, port or
    gap."""
    say = progress or (lambda _text: None)
    rules = rules or SendRules()
    if records is not None:
        # Imported here: the selection of flopshot-analyse --records (ranges, not each number).
        from flopshot.analysis.cli import RecordSelection

        if not isinstance(records, RecordSelection):
            records = RecordSelection.of(records)
    host, port = validate_endpoint(host, port)
    _check_host_name(host)
    if not (math.isfinite(gap_s) and 0 <= gap_s <= MAX_GAP_S):
        raise ValueError(f"the gap must be from 0 to {MAX_GAP_S:g} s")
    folder = Path(folder)
    if folder.name.endswith(names.PARTIAL_SUFFIX):
        raise SessionError(f"{folder}: a .partial folder is not a session")
    if not (folder / names.SESSION_JSON).is_file():
        raise SessionError(f"{folder}: not a session folder (no {names.SESSION_JSON})")

    def read() -> tuple[list[_Plan], set[int]]:
        try:
            data = read_session(folder)
        except (OSError, FormatError, ValueError) as exc:
            raise SessionError(f"{folder}: cannot read the session: {exc}") from exc
        chosen = [_plan(r) for r in data.records if records is None or r.number in records]
        return chosen, {r.number for r in data.records}

    plans, present = read()
    if analyse:
        todo = frozenset(p.ref.number for p in plans if _needs_analysis(p))
        if todo:
            _analyse(folder, todo, say)
            plans, present = read()
        else:
            say("Analysis: each selected shot record has a result.")

    summary = SendSummary(folder.name, dry_run)
    if records is not None:
        from flopshot.analysis.cli import NOT_FOUND_NAMED

        summary.not_found, summary.not_found_count = records.missing(present, NOT_FOUND_NAMED)
    target = f"{host}:{port}"
    say(
        f"Dry run: nothing goes to OpenGolfSim at {target}."
        if dry_run
        else f"Send to OpenGolfSim at {target} (an explicit send of recorded results, not the "
        f"live output; {gap_s:g} s between two shots). Each run sends each shot again."
    )

    output: OpenGolfSimOutput | None = None
    #: The record whose send found no connection: the command does not try the next records.
    no_connection: int | None = None
    #: The time (time.monotonic) when the last send ended; None before the first send.
    last_send: float | None = None
    try:
        for plan in plans:
            try:
                line = plan.line or _send_line(plan, rules)
            except Exception as exc:  # one record must not stop the run
                text = f"not sent: an error in the handling of the record: {_error_text(exc)}"
                line = RecordLine(plan.ref.number, NOT_SENT, text)
            if line.outcome == SENT and line.shot is not None:
                if dry_run:
                    payload = json.dumps(line.shot.to_payload(), separators=(",", ":"))
                    line.text = f"would send {line.text}\n  {payload}"
                elif no_connection is not None:
                    line.outcome = NOT_SENT
                    line.text = f"not sent: no connection (record {no_connection:04d}); {line.text}"
                else:
                    if last_send is not None:
                        wait = gap_s - (time.monotonic() - last_send)
                        if wait > 0:
                            sleep(wait)
                    if output is None:
                        output = output_factory(host, port, timeout_s=timeout_s)
                    if not _send(output, line):
                        no_connection = plan.ref.number
                    last_send = time.monotonic()
            summary.lines.append(line)
            say(f"record {plan.ref.number:04d}: {line.text}")
    finally:
        if output is not None:
            output.close()
    return summary


def _send_line(plan: _Plan, rules: SendRules) -> RecordLine:
    number = plan.ref.number
    current = plan.current
    notes = [*(current.notes if current else ()), *([plan.note] if plan.note else [])]

    def with_notes(text: str) -> str:
        return "; ".join([text, *notes])

    if current is None or current.file is None or current.file.data is None:
        return RecordLine(
            number, NOT_SENT, with_notes("not sent: no analysis result (give --analyse)")
        )
    f = current.file
    data = f.data
    assert data is not None
    head = f"{f.path.name} (origin {data.get('origin')}, analysis {data.get('analysis_version')})"
    result, reason = convert(data, record_number=number, file_name=f.path.name, rules=rules)
    if result is None:
        return RecordLine(number, NOT_SENT, with_notes(f"not sent: {head}: {reason}"))
    try:
        shot = result.to_opengolfsim()
    except ValueError as exc:
        # For example a ball speed so large that it is not finite in mph.
        text = f"not sent: {head}: the values cannot be converted for OpenGolfSim ({exc})"
        return RecordLine(number, NOT_SENT, with_notes(text))
    return RecordLine(
        number, SENT, with_notes(f"{head}: {describe(data, shot, rules)}"), shot, f.path.name
    )


#: The subclasses of ``ConnectionError`` that the socket gives: a connection that failed.
_SOCKET_CONNECTION_ERRORS = (
    ConnectionRefusedError,
    ConnectionResetError,
    ConnectionAbortedError,
    BrokenPipeError,
)


def is_refusal(exc: BaseException) -> bool:
    """True if ``exc`` from ``OpenGolfSimOutput.send_now`` is an answer of OpenGolfSim that
    refuses the shot (``Code`` or ``status`` 400 or more), not a connection that failed.

    The OpenGolfSim output gives a ``ConnectionError`` with a text and no ``errno`` for the
    refusal. The socket gives a subclass of ``ConnectionError`` with an ``errno`` (refused,
    reset, aborted, broken pipe). A subclass of ``ConnectionError`` without ``errno`` that is
    not one of the socket classes counts as a refusal too."""
    return (
        isinstance(exc, ConnectionError)
        and not isinstance(exc, _SOCKET_CONNECTION_ERRORS)
        and exc.errno is None
    )


def _send(output: OpenGolfSimOutput, line: RecordLine) -> bool:
    """Send the shot of ``line`` and put the outcome into it. False if the connection failed
    (not: an answer of OpenGolfSim that refuses the shot, or an answer that is not
    understood)."""
    assert line.shot is not None
    try:
        response = output.send_now(line.shot)
    except ValueError as exc:
        # send_now gives a ValueError only for the answer (not JSON, not an object, too long,
        # not UTF-8): the shot line went out before it.
        line.outcome = DELIVERED_UNCLEAR
        line.text = (
            f"delivered, but the answer of OpenGolfSim is not understood ({exc}): the shot can "
            "be in OpenGolfSim. Do not send this record again blindly: look in OpenGolfSim "
            f"first; {line.text}"
        )
        return True
    except Exception as exc:  # one record must not stop the run
        line.outcome = NOT_SENT
        if is_refusal(exc):
            line.text = f"OpenGolfSim refused the shot: {exc}; {line.text}"
            return True
        line.text = f"send failed: {exc}; {line.text}"
        return False
    if response is None:
        answer = "no answer"
    else:
        answer = json.dumps(response, separators=(",", ":"))
        if len(answer) > 200:
            answer = answer[:200] + "..."
    line.text = f"sent {line.text}; OpenGolfSim: {answer}"
    return True


# ---------------------------------------------------------------- the command


def _records(text: str) -> RecordSelection:
    # Imported here: the same form as flopshot-analyse --records, from its module.
    from flopshot.analysis.cli import parse_records

    try:
        return parse_records(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def _number(text: str) -> float:
    try:
        value = float(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"not a number: {text}") from exc
    if not math.isfinite(value):
        raise argparse.ArgumentTypeError(f"not a finite number: {text}")
    return value


def _rpm(text: str) -> float:
    value = _number(text)
    if not 0 <= value <= MAX_SPIN_IF_NONE_RPM:
        raise argparse.ArgumentTypeError(
            f"the spin rate must be from 0 to {MAX_SPIN_IF_NONE_RPM:.0f} rpm"
        )
    return value


def _seconds(text: str) -> float:
    value = _number(text)
    if value <= 0:
        raise argparse.ArgumentTypeError("the time-out must be more than 0 s")
    return value


def _gap(text: str) -> float:
    value = _number(text)
    if not 0 <= value <= MAX_GAP_S:
        raise argparse.ArgumentTypeError(f"the gap must be from 0 to {MAX_GAP_S:g} s")
    return value


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog=PROG,
        description="Send the current analysis result of each shot record of a recorded "
        "session to OpenGolfSim. This is an explicit action of the user, not the live "
        "output: the live output of the app sends only analysis.json with the origin live. "
        "By default a record goes only if its ball speed, VLA and HLA are measured and it has "
        "a spin rate. The command keeps no record of what it sent: each run sends each "
        "selected shot again, and OpenGolfSim then has it two times. A send only reads the "
        "session (--analyse can write result files).",
    )
    p.add_argument("session", type=Path, help="the session folder")
    p.add_argument(
        "--records",
        type=_records,
        default=None,
        help="only these record numbers, for example 3-10 or 1,4,7-9 (all)",
    )
    p.add_argument("--host", default=DEFAULT_HOST, help=f"OpenGolfSim host ({DEFAULT_HOST})")
    p.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"port ({DEFAULT_PORT})")
    p.add_argument(
        "--timeout", type=_seconds, default=2.0, help="seconds to connect and to wait (2)"
    )
    p.add_argument(
        "--gap",
        type=_gap,
        default=DEFAULT_GAP_S,
        metavar="SECONDS",
        help=f"the wait between two sent shots, 0 to {MAX_GAP_S:g} s ({DEFAULT_GAP_S:g}). "
        "OpenGolfSim very probably cannot play shots that arrive together; the right value is "
        "not measured on OpenGolfSim yet. No wait after the last shot and none with --dry-run",
    )
    p.add_argument(
        "--analyse",
        action="store_true",
        help="first do the analysis (the code of flopshot-analyse) for each selected shot "
        "record without a result; it takes the session lock and writes result files",
    )
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="show what would be sent; open no connection and send nothing",
    )
    p.add_argument(
        "--allow-estimated",
        action="store_true",
        help="also send an estimated ball speed, VLA and HLA, and a partial result (most "
        "synthetic shots need it)",
    )
    p.add_argument(
        "--missing-hla-as-zero",
        action="store_true",
        help="send a record without HLA (status none) with HLA 0",
    )
    p.add_argument(
        "--spin-if-none",
        type=_rpm,
        default=None,
        metavar="RPM",
        help="the spin rate to send for a record without spin rate (status none), 0 to "
        f"{MAX_SPIN_IF_NONE_RPM:.0f} rpm",
    )
    return p


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    rules = SendRules(
        allow_estimated=args.allow_estimated,
        missing_hla_as_zero=args.missing_hla_as_zero,
        spin_if_none_rpm=args.spin_if_none,
    )
    try:
        summary = run_send(
            args.session,
            records=args.records,
            host=args.host,
            port=args.port,
            timeout_s=args.timeout,
            gap_s=args.gap,
            rules=rules,
            analyse=args.analyse,
            dry_run=args.dry_run,
            progress=lambda line: print(line, flush=True),
        )
    except SessionError as exc:
        print(f"{PROG}: {exc}", file=sys.stderr)
        return EXIT_SESSION
    except ValueError as exc:
        print(f"{PROG}: {exc}", file=sys.stderr)
        return EXIT_BAD_ARGUMENT
    print(summary.text())
    return summary.exit_status


if __name__ == "__main__":
    raise SystemExit(main())
