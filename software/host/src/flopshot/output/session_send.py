"""The command ``flopshot-opengolfsim-send``: send the shot data of a recorded session to
OpenGolfSim (shot record format, sections 12.2 and 12.9; docs/opengolfsim-output.md, section
"Send a recorded session").

    flopshot-opengolfsim-send <session folder> [--records 3-10] [--host H] [--port P]
                              [--analyse] [--dry-run] [--allow-estimated]
                              [--missing-hla-as-zero] [--spin-if-none RPM]

This command is an explicit action of the user. It is not the live output. The live output of
the app (``OpenGolfSimBridge``) sends only ``analysis.json`` with ``origin`` ``"live"``
(section 12.9), and this command does not change that rule. This command sends the results of
the replay tool (``flopshot-analyse``, origin ``"replay"``) and of the other origins only when
the user starts it.

For each shot record of the session (or of ``--records``):

- It reads the current result of the record: the analysis result with the highest
  ``analysis_version`` (compared as version numbers), then the highest ``run`` (section 12.2,
  "the best shot data of the record"). A file that it cannot read does not count; the line of
  the record tells it.
- It converts the result with the reader of the OpenGolfSim output
  (``flopshot.output.integration.shot_result_from_analysis`` with ``require_live=False``) and
  sends it with ``OpenGolfSimOutput.send_now`` (one connection for each shot). If the
  connection fails (refused, timed out), the command does not try the next records: their
  lines tell "no connection". An answer of OpenGolfSim that refuses one shot does not stop
  the next records.
- It never sends: a missed-shot record, a record with the label false trigger or bad capture,
  a record of a manual trigger (``is_eligible_record`` of the OpenGolfSim output), or a result
  with ``result`` ``"failed"``.
- The rule of the values. By default it sends a record only if the ball speed and the VLA are
  ``"measured"``, the HLA is ``"measured"``, and the spin rate has a value (``"measured"`` or
  ``"estimated"``: until Vision 8 the spin rate comes from the spin model and is always
  ``"estimated"``). ``--allow-estimated`` also sends an ``"estimated"`` ball speed, VLA and
  HLA. ``--missing-hla-as-zero`` sends a record without HLA (status ``"none"``) with HLA 0.
  ``--spin-if-none RPM`` sends that spin rate for a record without spin rate. A spin axis
  without a value is sent as 0 (pure back spin): that is the rule of the spin model (section
  12.5).

The checks of the capture (``checks.verdict``, the ball in the two cameras, the controller
record) are a gate of the live output only. For a recorded session the analysis examined the
images, and the value status of the result is the gate. The line of the record shows the note.

``--analyse`` first does the analysis (``flopshot.analysis.cli.run_replay``, the code of
``flopshot-analyse``) for each selected shot record that has no result. That analysis takes the
session lock while it writes, as ``flopshot-analyse`` does: it refuses a session that an app has
open. A send without ``--analyse`` only reads: it does not take the session lock and it changes
no file of the session. ``--dry-run`` shows what the command would send and opens no
connection.

Exit status: 0 when each selected shot record was sent (or, with ``--dry-run``, would be sent),
1 when a selected shot record was not sent (its line tells why), when a send failed, or when a
selected record number is not in the session, 2 for a bad argument, 3 when the session cannot
be used (not a session folder, cannot be read, or in use for ``--analyse``). The records that
are never sent (missed shot, false trigger, bad capture, manual trigger) do not change the exit
status.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import math
import sys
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
from flopshot.storage.results import ResultFile, result_files, version_key

if TYPE_CHECKING:
    from flopshot.analysis.cli import RecordSelection

PROG = "flopshot-opengolfsim-send"

EXIT_OK = 0
EXIT_NOT_SENT = 1
EXIT_BAD_ARGUMENT = 2
EXIT_SESSION = 3

#: The outcome of one record.
SENT = "sent"
"""Sent to OpenGolfSim (with ``--dry-run``: would be sent)."""
NOT_SENT = "not sent"
"""A shot record that was not sent: the rule of the values, no result, a failed result, a
record that cannot be read, or a send that failed. It gives the exit status 1."""
NEVER = "never sent"
"""A record that is never sent: a missed shot, a false trigger, a bad capture, a manual
trigger. It does not change the exit status."""

#: The reasons of ``is_eligible_record`` that refuse a record also in a recorded session.
REFUSED_REASONS = ("missed record", "not a shot record", "false trigger", "bad capture")
MANUAL_REASON = "manual trigger"
#: The reasons of ``is_eligible_record`` that are a gate of the live output only: the capture
#: checks. ``is_eligible_record`` stops at the first reason, so the labels after it are
#: examined here again.
LIVE_ONLY_REASONS = (
    "incomplete controller record",
    "capture checks failed",
    "ball not seen in both cameras",
)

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
        if self.count(NOT_SENT) or self.not_found_count:
            return EXIT_NOT_SENT
        return EXIT_OK

    def text(self) -> str:
        verb = "would be sent (dry run: no connection)" if self.dry_run else "sent"
        text = (
            f"Session {self.session}: {self.count(SENT)} {verb}, {self.count(NOT_SENT)} not "
            f"sent, {self.count(NEVER)} never sent (missed shot, false trigger, bad capture or "
            "manual trigger)."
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
    """The analysis result with the highest ``analysis_version`` (as version numbers), then the
    highest ``run`` (shot record format, section 12.2). A result whose ``analysis_version`` is
    not a version number (for example the empty analysis of the benchmark) counts as older than
    each version number. A file that cannot be read does not count: a note tells it."""
    notes: list[str] = []
    later = False
    best: ResultFile | None = None
    best_key: tuple[tuple[int, ...], int] | None = None
    for f in result_files(record_dir):
        if f.data is None:
            if f.later_format:
                later = True
                notes.append(f"{f.path.name} is from a newer format that this program cannot read")
            else:
                notes.append(f"{f.path.name} cannot be read ({f.problem})")
            continue
        key = (version_key(f.data.get("analysis_version")) or (), f.run)
        if best_key is None or key > best_key:
            best, best_key = f, key
    return CurrentResult(best, tuple(notes), later)


# ---------------------------------------------------------------- the rules


def _record_gate(record: ShotRecord) -> tuple[str | None, str]:
    """``(reason, note)``: the reason why the record is never sent (None: it can be sent), and
    a note about a gate of the live output that does not apply to a recorded result."""
    ok, reason = is_eligible_record(record)
    if ok:
        return None, ""
    if reason not in LIVE_ONLY_REASONS:
        return reason, ""
    # is_eligible_record stopped at a capture check: examine the labels and the trigger here.
    if record.labels.false_trigger:
        return "false trigger", ""
    if record.labels.bad_capture:
        return "bad capture", ""
    trigger = record.trigger
    if trigger is None and isinstance(record.controller_record, Mapping):
        trigger = record.controller_record.get("trigger")
    if trigger == "manual":
        return MANUAL_REASON, ""
    return None, f"capture checks: {reason} (a gate of the live output only)"


def _value(shot: Mapping[str, Any], key: str) -> tuple[float | None, str]:
    entry = shot.get(key)
    if not isinstance(entry, Mapping):
        return None, "missing"
    status = str(entry.get("status"))
    raw = entry.get("value")
    value = float(raw) if isinstance(raw, int | float) and not isinstance(raw, bool) else None
    return value, status


def _refusal(data: Mapping[str, Any], rules: SendRules) -> str | None:
    """Why the rule of the values refuses the result, or None."""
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
        return None, "the reader of the OpenGolfSim output refused the file (bad values)"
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


def _plan(ref: RecordRef) -> _Plan:
    """The gate of the record (no result file read yet)."""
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
    """A shot record that can be sent and has no result file that can be read."""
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


def run_send(
    folder: Path,
    *,
    records: RecordSelection | Iterable[int] | None = None,
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    timeout_s: float = 2.0,
    rules: SendRules | None = None,
    analyse: bool = False,
    dry_run: bool = False,
    progress: Progress | None = None,
    output_factory: Callable[..., OpenGolfSimOutput] = OpenGolfSimOutput,
) -> SendSummary:
    """Send the current results of the shot records of the session ``folder`` (see the module
    text). ``SessionError`` if the session cannot be used; ``ValueError`` for a bad host or
    port."""
    say = progress or (lambda _text: None)
    rules = rules or SendRules()
    if records is not None:
        # Imported here: the selection of flopshot-analyse --records (ranges, not each number).
        from flopshot.analysis.cli import RecordSelection

        if not isinstance(records, RecordSelection):
            records = RecordSelection.of(records)
    host, port = validate_endpoint(host, port)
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
        "live output)."
    )

    output: OpenGolfSimOutput | None = None
    #: The record whose send found no connection: the command does not try the next records.
    no_connection: int | None = None
    try:
        for plan in plans:
            line = plan.line or _send_line(plan, rules)
            if line.outcome == SENT and line.shot is not None:
                if dry_run:
                    payload = json.dumps(line.shot.to_payload(), separators=(",", ":"))
                    line.text = f"would send {line.text}\n  {payload}"
                elif no_connection is not None:
                    line.outcome = NOT_SENT
                    line.text = f"not sent: no connection (record {no_connection:04d}); {line.text}"
                else:
                    if output is None:
                        output = output_factory(host, port, timeout_s=timeout_s)
                    if not _send(output, line):
                        no_connection = plan.ref.number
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
    result, reason = convert(data, record_number=number, file_name=f.path.name, rules=rules)
    head = f"{f.path.name} (origin {data.get('origin')}, analysis {data.get('analysis_version')})"
    if result is None:
        return RecordLine(number, NOT_SENT, with_notes(f"not sent: {head}: {reason}"))
    shot = result.to_opengolfsim()
    return RecordLine(
        number, SENT, with_notes(f"{head}: {describe(data, shot, rules)}"), shot, f.path.name
    )


def _send(output: OpenGolfSimOutput, line: RecordLine) -> bool:
    """Send the shot of ``line`` and put the outcome into it. False if the connection failed
    (not: an answer of OpenGolfSim that refuses the shot, or an answer that is not JSON)."""
    assert line.shot is not None
    try:
        response = output.send_now(line.shot)
    except (OSError, ValueError, RuntimeError) as exc:
        line.outcome = NOT_SENT
        line.text = f"send failed: {exc}; {line.text}"
        # OpenGolfSimOutput gives exactly ConnectionError or ValueError for an answer of
        # OpenGolfSim; a subclass of OSError (refused, timed out) is the connection.
        return type(exc) is ConnectionError or isinstance(exc, ValueError)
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


def _rpm(text: str) -> float:
    try:
        value = float(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"not a number: {text}") from exc
    if not math.isfinite(value) or value < 0:
        raise argparse.ArgumentTypeError("the spin rate must be a finite number, 0 or more")
    return value


def _seconds(text: str) -> float:
    try:
        value = float(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"not a number: {text}") from exc
    if not math.isfinite(value) or value <= 0:
        raise argparse.ArgumentTypeError("the time-out must be more than 0 s")
    return value


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog=PROG,
        description="Send the current analysis result of each shot record of a recorded "
        "session to OpenGolfSim. This is an explicit action of the user, not the live "
        "output: the live output of the app sends only analysis.json with the origin live. "
        "By default a record goes only if its ball speed, VLA and HLA are measured and it has "
        "a spin rate. A send only reads the session.",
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
        "--analyse",
        action="store_true",
        help="first do the analysis (the code of flopshot-analyse) for each selected shot "
        "record without a result; it takes the session lock while it writes",
    )
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="show what would be sent; open no connection and send nothing",
    )
    p.add_argument(
        "--allow-estimated",
        action="store_true",
        help="also send an estimated ball speed, VLA and HLA (most synthetic shots need it)",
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
        help="the spin rate to send for a record without spin rate (status none)",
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
