"""The command ``flopshot-analyse``: the replay tool (task V4-T6, issue #88; vision-design.md
section 12.4; shot record format, sections 12.1 and 12.2).

    flopshot-analyse <session folder> [--records 3-10] [--detector classic]
                     [--calibration auto|synthetic|none] [--force] [--utc <time>]

It does the analysis on the shot records of a recorded session, without the app, and adds an
analysis result file to each record:

- It takes the session lock (``session.lock``, shot record format section 6.1) before it reads
  the session, and keeps it to the end. If an app has the session open, the command refuses
  the session and writes nothing (section 12.2). It does not wait.
- It reads the session and the records with ``flopshot.storage.reader``. It ignores the
  ``.partial`` folders. A missed-shot record gets no result (section 12.1).
- For each shot record, the rule for a newer analysis (``flopshot.storage.results.decide``)
  tells if it writes: ``analysis.json`` for a record without a result, ``analysis_<n>.json``
  when this analysis is newer than each result of the record (``analysis_version``, then
  ``settings_version``, then ``detector_version``), or with ``--force``. A file that is there
  does not change (section 12.2).
- The result has the origin ``"replay"``. ``flopshot.analysis.result`` makes the object;
  ``flopshot.storage.results.write_analysis_file`` checks it and writes it (temporary file,
  then a name operation that does not replace a file). The raw files of the record do not
  change.
- If the analysis stops with an exception, or the record cannot be read, the result is
  ``"failed"`` with the reason in ``error`` (section 12.1). The command continues with the
  next record.
- The records are analysed one after the other, in one thread.

Calibration (``--calibration``). The calibration files of Vision 3 do not exist yet.

- ``auto`` (default): ``synthetic`` for a session with the synthetic mark (shot record format
  section 6.1), else ``none``.
- ``synthetic``: ``flopshot.synth.calibration.SyntheticCalibrationProvider``. It gives the
  values of a perfect calibration from the rig and the geometry of ``truth.json`` only, never
  the shot data (vision-design.md section 12.5). Only for a session with the synthetic mark.
  The result has ``calibration_id`` and ``session_calibration_id`` ``"synthetic"``.
- ``none``: no camera calibration and no session calibration. The analysis uses the nominal
  lens and one camera (vision-design.md section 11.4); ``calibration_id`` is ``null``.

Exit status: 0 when each selected shot record has a result (new or already there), 1 when a
record had an error (an exception, a record that cannot be read, a write that failed), 2 for a
bad argument, 3 when the session cannot be used (not a session folder, in use, cannot be read).
"""

from __future__ import annotations

import argparse
import importlib
import logging
import re
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from flopshot.analysis.calibration import CalibrationProvider
from flopshot.analysis.detect import ClassicDetector, Detector
from flopshot.analysis.pipeline import analyse_record, record_input
from flopshot.analysis.result import current_versions, failed_json, to_json
from flopshot.analysis.types import SHOT_KEYS
from flopshot.storage import names
from flopshot.storage.events import utc_now
from flopshot.storage.lock import SessionInUseError, SessionLock
from flopshot.storage.model import AppInfo, ShotRecord
from flopshot.storage.reader import FormatError, SessionData, read_session, read_shot
from flopshot.storage.results import (
    FORCED,
    NEWER,
    NOT_KNOWN,
    OLDER,
    ORIGIN_REPLAY,
    UP_TO_DATE,
    Decision,
    decide,
    write_analysis_file,
)

log = logging.getLogger(__name__)

PROG = "flopshot-analyse"
ORIGIN = ORIGIN_REPLAY

CALIBRATION_AUTO = "auto"
CALIBRATION_SYNTHETIC = "synthetic"
CALIBRATION_NONE = "none"
CALIBRATIONS = (CALIBRATION_AUTO, CALIBRATION_SYNTHETIC, CALIBRATION_NONE)

DETECTORS: dict[str, Callable[[], Detector]] = {"classic": ClassicDetector}
"""The detectors that the command can use (vision-design.md section 12.4)."""

EXIT_OK = 0
EXIT_RECORD_ERROR = 1
EXIT_BAD_ARGUMENT = 2
EXIT_SESSION = 3


class ReplayError(RuntimeError):
    """The command cannot use the session (the reason is in the text)."""


# ---------------------------------------------------------------- arguments


def parse_records(text: str) -> frozenset[int]:
    """``"3-10"``, ``"5"`` or ``"1,4,7-9"``: the record numbers. ``ValueError`` if bad. The same
    form as ``flopshot-benchmark --records``."""
    out: set[int] = set()
    for part in text.split(","):
        m = re.fullmatch(r"(\d+)(?:-(\d+))?", part.strip())
        if m is None:
            raise ValueError(f"bad record selection {text!r}: give for example 3-10 or 1,4,7-9")
        lo = int(m.group(1))
        hi = int(m.group(2)) if m.group(2) else lo
        if lo < 1 or hi < lo:
            raise ValueError(f"bad record range {part.strip()!r}")
        out.update(range(lo, hi + 1))
    return frozenset(out)


# ---------------------------------------------------------------- calibration


@dataclass(frozen=True, slots=True)
class CalibrationChoice:
    """The calibration source of a run: the name, the provider (``None``: no calibration) and a
    line for the user."""

    name: str
    provider: CalibrationProvider | None
    note: str


def select_calibration(choice: str, session: SessionData) -> CalibrationChoice:
    """The calibration source for ``--calibration`` (see the module text). ``ReplayError`` for
    ``synthetic`` on a session without the synthetic mark."""
    if choice not in CALIBRATIONS:
        raise ValueError(f"unknown calibration {choice!r}: give {', '.join(CALIBRATIONS)}")
    synthetic = session.info.synthetic is not None
    if choice == CALIBRATION_AUTO:
        choice = CALIBRATION_SYNTHETIC if synthetic else CALIBRATION_NONE
    if choice == CALIBRATION_NONE:
        return CalibrationChoice(
            CALIBRATION_NONE,
            None,
            "Calibration: none. No camera calibration and no session calibration: the "
            "analysis uses the nominal lens and one camera (vision design, section 11.4).",
        )
    if not synthetic:
        raise ReplayError(
            f"{session.folder.name}: not a synthetic session. The synthetic calibration is "
            "only for a session with the synthetic mark: give --calibration none."
        )
    # Imported here: only a synthetic session needs the generator package.
    module = importlib.import_module("flopshot.synth.calibration")
    return CalibrationChoice(
        CALIBRATION_SYNTHETIC,
        module.SyntheticCalibrationProvider(),
        "Calibration: synthetic. The values of a perfect calibration from the rig and the "
        "geometry of truth.json of the synthetic session "
        "(flopshot.synth.calibration.SyntheticCalibrationProvider).",
    )


# ---------------------------------------------------------------- the run


#: The outcome of one record.
WRITTEN = "written"
FAILED = "failed"
SKIPPED = "skipped"
MISSED = "missed"
ERROR = "error"


@dataclass(slots=True)
class RecordLine:
    """The outcome of one record, for the summary."""

    number: int
    outcome: str
    text: str
    file: str | None = None
    run: int | None = None


@dataclass(slots=True)
class ReplaySummary:
    """The result of a run on one session."""

    session: str
    calibration: CalibrationChoice
    versions: dict[str, str]
    lines: list[RecordLine] = field(default_factory=list)
    partial: int = 0
    not_found: list[int] = field(default_factory=list)
    seconds: float = 0.0

    def count(self, outcome: str) -> int:
        return sum(1 for line in self.lines if line.outcome == outcome)

    @property
    def errors(self) -> int:
        """The records with an error: an exception, a record that cannot be read, or a write
        that failed."""
        return sum(1 for line in self.lines if line.outcome in (FAILED, ERROR))

    def text(self) -> str:
        shots = sum(1 for line in self.lines if line.outcome != MISSED)
        parts = [
            f"{self.count(WRITTEN)} written",
            f"{self.count(SKIPPED)} not analysed again",
            f"{self.count(FAILED)} failed with an error",
            f"{self.count(ERROR)} not written",
        ]
        text = (
            f"Session {self.session}: {shots} shot record(s): {', '.join(parts)}. "
            f"{self.count(MISSED)} missed-shot record(s): no analysis. "
            f"{self.partial} .partial folder(s) ignored."
        )
        if self.not_found:
            text += f" Not in the session: {', '.join(str(n) for n in self.not_found)}."
        return text + f" Time: {self.seconds:.1f} s."


Progress = Callable[[str], None]


def _status_line(obj: dict[str, Any]) -> str:
    status = ", ".join(f"{k} {obj['shot'][k]['status']}" for k in SHOT_KEYS)
    flags = " ".join(f["name"] for f in obj["quality"]["flags"]) or "none"
    return f"result {obj['result']}; {status}; flags: {flags}"


def _skip_text(decision: Decision) -> str:
    f = decision.file
    name = f.path.name if f is not None else "a result file"
    version = (f.data or {}).get("analysis_version", "?") if f is not None else "?"
    if decision.action == UP_TO_DATE:
        return f"not analysed again: {name} has the same versions (analysis {version})"
    if decision.action == OLDER:
        return (
            f"not analysed again: {name} is from a newer analysis ({version}); an older "
            "analysis writes no file into the record folder"
        )
    if decision.action == NOT_KNOWN:
        return f"not analysed again: {name} cannot be compared (give --force to add a result)"
    return f"not analysed again ({decision.action})"


def _one_record(
    data: SessionData,
    ref: Any,
    *,
    detector: Detector,
    calibration: CalibrationChoice,
    versions: dict[str, str],
    app: AppInfo,
    created_utc: str | None,
    force: bool,
) -> RecordLine:
    decision = decide(ref.path, versions, force=force)
    notes = [f"{f.path.name} cannot be read ({f.problem})" for f in decision.unreadable]
    if not decision.write:
        return RecordLine(ref.number, SKIPPED, "; ".join([_skip_text(decision), *notes]))

    build: Callable[[int], dict[str, Any]]
    outcome = WRITTEN
    try:
        record: ShotRecord | None = read_shot(ref.path)
    except (OSError, FormatError, ValueError) as exc:
        record = None
        error = f"The record cannot be read: {exc}"
    if record is None:
        outcome = FAILED
        when = created_utc or utc_now()

        def build(run: int) -> dict[str, Any]:
            return failed_json(
                error,
                run,
                ORIGIN,
                record_number=ref.number,
                session_id=data.info.session_id,
                created_utc=when,
                app=app,
                versions=versions,
            )

    else:
        start = time.perf_counter()
        try:
            inp = record_input(data, ref.path, record, calibration.provider)
            result = analyse_record(inp, detector)
        except Exception as exc:  # section 12.1: the caller writes a failed result
            log.exception("the analysis of record %s stopped", ref.number)
            result = None
            error = f"The analysis stopped with an error: {type(exc).__name__}: {exc}"
        duration_ms = round((time.perf_counter() - start) * 1000)
        when = created_utc or utc_now()
        rec = record
        if result is None:
            outcome = FAILED

            def build(run: int) -> dict[str, Any]:
                return failed_json(
                    error,
                    run,
                    ORIGIN,
                    record_number=rec.number,
                    session_id=rec.session_id,
                    created_utc=when,
                    app=app,
                    versions=versions,
                    duration_ms=duration_ms,
                )

        else:

            def build(run: int) -> dict[str, Any]:
                return to_json(
                    result,
                    run,
                    ORIGIN,
                    record_number=rec.number,
                    session_id=rec.session_id,
                    created_utc=when,
                    app=app,
                    clock=rec.clock,
                    radar=inp.radar,
                    duration_ms=duration_ms,
                )

    try:
        run, path = write_analysis_file(ref.path, build, check=True)
    except (OSError, ValueError) as exc:
        log.error("the result of record %s cannot be written: %s", ref.number, exc)
        return RecordLine(ref.number, ERROR, f"no result written: {exc}")
    obj = build(run)
    why = {NEWER: " (newer analysis)", FORCED: " (forced)"}.get(decision.action, "")
    text = f"{path.name}{why}: " + (
        f"failed: {obj['error']}" if outcome == FAILED else _status_line(obj)
    )
    return RecordLine(ref.number, outcome, "; ".join([text, *notes]), path.name, run)


def run_replay(
    folder: Path,
    *,
    records: frozenset[int] | None = None,
    detector: str = "classic",
    calibration: str = CALIBRATION_AUTO,
    force: bool = False,
    created_utc: str | None = None,
    progress: Progress | None = None,
) -> ReplaySummary:
    """Do the analysis on the shot records of the session ``folder`` and write the results
    (see the module text). ``records``: only these record numbers (None: all).
    ``created_utc``: the time in ``created_utc`` of the results (None: the computer time when
    each result is complete). ``ReplayError`` if the session cannot be used."""
    say = progress or (lambda _text: None)
    folder = Path(folder)
    if detector not in DETECTORS:
        raise ValueError(f"unknown detector {detector!r}: give {', '.join(DETECTORS)}")
    if folder.name.endswith(names.PARTIAL_SUFFIX):
        raise ReplayError(f"{folder}: a .partial folder is not a session")
    if not (folder / names.SESSION_JSON).is_file():
        raise ReplayError(f"{folder}: not a session folder (no {names.SESSION_JSON})")
    start = time.perf_counter()
    try:
        lock = SessionLock.acquire(folder)
    except SessionInUseError as exc:
        raise ReplayError(f"{exc} {PROG} writes nothing into a session that is open.") from exc
    except OSError as exc:
        raise ReplayError(f"{folder}: cannot take the session lock: {exc}") from exc
    try:
        try:
            data = read_session(folder)
        except (OSError, FormatError, ValueError) as exc:
            raise ReplayError(f"{folder}: cannot read the session: {exc}") from exc
        choice = select_calibration(calibration, data)
        det = DETECTORS[detector]()
        versions = current_versions(det)
        summary = ReplaySummary(folder.name, choice, versions, partial=len(data.partial))
        say(choice.note)
        say(
            "Analysis {analysis_version}, settings {settings_version}, detector {detector} "
            "{detector_version}.".format(**versions)
        )
        app = AppInfo.current()
        present = {ref.number for ref in data.records}
        if records is not None:
            summary.not_found = sorted(records - present)
        for ref in data.records:
            if records is not None and ref.number not in records:
                continue
            if ref.kind != names.SHOT:
                line = RecordLine(ref.number, MISSED, "missed-shot record: no analysis")
            else:
                line = _one_record(
                    data,
                    ref,
                    detector=det,
                    calibration=choice,
                    versions=versions,
                    app=app,
                    created_utc=created_utc,
                    force=force,
                )
            summary.lines.append(line)
            say(f"record {ref.number:04d}: {line.text}")
    finally:
        lock.release()
    summary.seconds = time.perf_counter() - start
    return summary


# ---------------------------------------------------------------- the command


def _utc(text: str) -> str:
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"not an ISO 8601 time: {text}") from exc
    if dt.tzinfo is None:
        raise argparse.ArgumentTypeError("give the time with a time zone, for example ...Z")
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _records(text: str) -> frozenset[int]:
    try:
        return parse_records(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog=PROG,
        description="Do the analysis on the shot records of a recorded session and add "
        "analysis.json (or analysis_<n>.json for a newer analysis) to each record, with the "
        "origin replay. The raw files do not change.",
    )
    p.add_argument("session", type=Path, help="the session folder")
    p.add_argument(
        "--records",
        type=_records,
        default=None,
        help="only these record numbers, for example 3-10 or 1,4,7-9 (all)",
    )
    p.add_argument(
        "--detector",
        choices=sorted(DETECTORS),
        default="classic",
        help="the detector of the ball images (classic)",
    )
    p.add_argument(
        "--calibration",
        choices=CALIBRATIONS,
        default=CALIBRATION_AUTO,
        help="auto: synthetic for a synthetic session, else none; synthetic: the perfect "
        "calibration of a synthetic session from truth.json (rig and geometry only); none: "
        "no calibration, the nominal lens (auto)",
    )
    p.add_argument(
        "--force",
        action="store_true",
        help="add a result also to a record that has a result of the same or a newer "
        "analysis (a new analysis_<n>.json; no file changes)",
    )
    p.add_argument(
        "--utc",
        type=_utc,
        default=None,
        help="the time for created_utc of the results, ISO 8601 (the computer time)",
    )
    return p


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        summary = run_replay(
            args.session,
            records=args.records,
            detector=args.detector,
            calibration=args.calibration,
            force=args.force,
            created_utc=args.utc,
            progress=lambda line: print(line, flush=True),
        )
    except ReplayError as exc:
        print(f"{PROG}: {exc}", file=sys.stderr)
        return EXIT_SESSION
    except ValueError as exc:
        print(f"{PROG}: {exc}", file=sys.stderr)
        return EXIT_BAD_ARGUMENT
    print(summary.text())
    return EXIT_RECORD_ERROR if summary.errors else EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
