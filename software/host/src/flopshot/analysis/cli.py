"""The command ``flopshot-analyse``: the replay tool (task V4-T6, issue #88; vision-design.md
section 12.4; shot record format, sections 12.1 and 12.2).

    flopshot-analyse <session folder> [--records 3-10] [--detector classic]
                     [--calibration auto|real|synthetic|none]
                     [--session-calibration latest|<id>|<file>]
                     [--force] [--utc <time>] [--debug]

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
  ``settings_version``, then ``detector_version``), or with ``--force``. ``--force`` adds a
  file over a result of the same versions or of versions that cannot be compared, but never
  over a result of a newer analysis or a file of a later ``format_version``: an older
  analysis writes outside the record folder. A file that is there does not change (section
  12.2).
- The result has the origin ``"replay"``. ``flopshot.analysis.result`` makes the object;
  ``flopshot.storage.results.write_analysis_file`` checks it and writes it (temporary file,
  then a name operation that does not replace a file). The raw files of the record do not
  change.
- If the analysis stops with an exception, or the record cannot be read, the result is
  ``"failed"`` with the reason in ``error`` (section 12.1). The command continues with the
  next record. Any other exception in the work on one record (for example a record folder
  that cannot be listed, or a write that fails) gives no file and the outcome "not written";
  the command also continues.
- Each error is one line for the user (the type and the text of the exception). ``--debug``
  also shows the debug messages and the traceback of each error.
- The records are analysed one after the other, in one thread. Ctrl-C stops the run: the
  command releases the lock, writes one line and exits with the status 130. The results
  written before stay.

Calibration (``--calibration``).

- ``auto`` (default): ``synthetic`` for a session with the synthetic mark (shot record format
  section 6.1), also when its ``session.json`` names a camera calibration; else ``real`` when
  the session names a camera calibration or has session calibrations; else ``none``.
- ``real``: ``flopshot.calibration.store.RealCalibrationProvider``: the camera calibration of
  the calibration store and the session calibrations of the session.
- ``synthetic``: ``flopshot.synth.calibration.SyntheticCalibrationProvider``. It gives the
  values of a perfect calibration from the rig and the geometry of ``truth.json`` only, never
  the shot data (vision-design.md section 12.5). Only for a session with the synthetic mark.
  The result has ``calibration_id`` and ``session_calibration_id`` ``"synthetic"``.
- ``none``: no camera calibration and no session calibration. The analysis uses the default
  lens (the measured lens of one unit, ``flopshot.analysis.default_lens``) and one camera
  (vision-design.md section 11.4); ``calibration_id`` is ``null``.

Session calibration by hand (``--session-calibration``, issue #693). Without the option, the newest
session calibration before each record applies (vision-design.md section 11.1). With it, one session
calibration applies to each selected record, also one that was made after the shots: ``latest``
(the newest of the session that did not fail), an identifier of the session, or a file (also of
another session). Only for the real calibration. The user is sure that the unit did not move between
the shots and that session calibration. A record that has a result of the same versions also needs
``--force``: without it the record is not analysed, and the summary tells it (the exit status stays
0). The result has the object ``session_calibration_by_hand`` (shot record format, section 12.3).

Exit status: 0 when each selected shot record has a result (new or already there), 1 when a
record had an error (an exception, a record that cannot be read, a write that failed), 2 for a
bad argument, 3 when the session cannot be used (not a session folder, in use, cannot be read),
130 after Ctrl-C.
"""

from __future__ import annotations

import argparse
import importlib
import logging
import re
import sys
import time
from collections.abc import Callable, Collection, Iterable, Sequence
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
    LATER_FORMAT,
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
CALIBRATION_REAL = "real"
CALIBRATION_SYNTHETIC = "synthetic"
CALIBRATION_NONE = "none"
CALIBRATIONS = (CALIBRATION_AUTO, CALIBRATION_REAL, CALIBRATION_SYNTHETIC, CALIBRATION_NONE)

DETECTORS: dict[str, Callable[[], Detector]] = {"classic": ClassicDetector}
"""The detectors that the command can use (vision-design.md section 12.4)."""

EXIT_OK = 0
EXIT_RECORD_ERROR = 1
EXIT_BAD_ARGUMENT = 2
EXIT_SESSION = 3
EXIT_INTERRUPTED = 130
"""Ctrl-C: 128 + the number of the signal SIGINT, as a shell gives it."""


class ReplayError(RuntimeError):
    """The command cannot use the session (the reason is in the text)."""


# ---------------------------------------------------------------- arguments


#: The largest number of digits of a record number in ``--records``. Python refuses to read a
#: whole number of more than 4300 digits; a record number never has so many.
MAX_DIGITS = 18


@dataclass(frozen=True, slots=True)
class RecordSelection:
    """The record numbers of ``--records``: ranges ``(first, last)``, not each number. A range
    such as ``1-10000000000`` takes no memory; ``n in selection`` tests a number."""

    ranges: tuple[tuple[int, int], ...]

    @classmethod
    def of(cls, numbers: Iterable[int]) -> RecordSelection:
        return cls(tuple((n, n) for n in sorted(set(numbers))))

    def __contains__(self, number: object) -> bool:
        return isinstance(number, int) and any(lo <= number <= hi for lo, hi in self.ranges)

    def merged(self) -> list[tuple[int, int]]:
        """The ranges in sequence, with overlaps and neighbours joined."""
        out: list[tuple[int, int]] = []
        for lo, hi in sorted(self.ranges):
            if out and lo <= out[-1][1] + 1:
                out[-1] = (out[-1][0], max(out[-1][1], hi))
            else:
                out.append((lo, hi))
        return out

    def text(self) -> str:
        """The selection as a text for ``--records``, for example ``1,4,7-9``."""
        return ",".join(str(lo) if lo == hi else f"{lo}-{hi}" for lo, hi in self.merged())

    def count(self) -> int:
        """How many numbers the selection has."""
        return sum(hi - lo + 1 for lo, hi in self.merged())

    def missing(self, present: Collection[int], first: int) -> tuple[list[int], int]:
        """The numbers of the selection that are not in ``present``: the first ``first`` of
        them and the count of all of them. The work is in proportion to ``len(present)``,
        not to the size of the ranges."""
        have = set(present)
        found = sum(1 for n in have if n in self)
        names: list[int] = []
        for lo, hi in self.merged():
            n = lo
            while n <= hi and len(names) < first:
                if n not in have:
                    names.append(n)
                n += 1
            if len(names) >= first:
                break
        return names, self.count() - found


def parse_records(text: str) -> RecordSelection:
    """``"3-10"``, ``"5"`` or ``"1,4,7-9"``: the record numbers (ASCII digits only).
    ``ValueError`` if bad. The same form as ``flopshot-benchmark --records``."""
    ranges: list[tuple[int, int]] = []
    for part in text.split(","):
        m = re.fullmatch(r"([0-9]+)(?:-([0-9]+))?", part.strip())
        if m is None:
            raise ValueError(f"bad record selection {text!r}: give for example 3-10 or 1,4,7-9")
        if any(g is not None and len(g.lstrip("0")) > MAX_DIGITS for g in m.groups()):
            raise ValueError(f"bad record range {part.strip()!r}: the number is too large")
        lo = int(m.group(1))
        hi = int(m.group(2)) if m.group(2) else lo
        if lo < 1 or hi < lo:
            raise ValueError(f"bad record range {part.strip()!r}")
        ranges.append((lo, hi))
    return RecordSelection(tuple(ranges))


# ---------------------------------------------------------------- calibration


@dataclass(frozen=True, slots=True)
class CalibrationChoice:
    """The calibration source of a run: the name, the provider (``None``: no calibration) and a
    line for the user."""

    name: str
    provider: CalibrationProvider | None
    note: str
    #: Only with ``--session-calibration``: ``session_calibration_by_hand`` of a record.
    by_hand: Callable[[SessionData, ShotRecord], dict[str, Any]] | None = None


def _given_calibration(choice: str, given: str, session: SessionData) -> CalibrationChoice:
    """The real calibration with the session calibration ``given`` (``--session-calibration``).
    ``ReplayError`` if it cannot be used, or if its camera calibration is not in the store."""
    cal_mod = importlib.import_module("flopshot.calibration.store")
    if choice in (CALIBRATION_SYNTHETIC, CALIBRATION_NONE) or (
        choice == CALIBRATION_AUTO and session.info.synthetic is not None
    ):
        raise ReplayError("--session-calibration is only for --calibration real")
    try:
        found = cal_mod.chosen_session_calibration(session.folder, given)
        provider = cal_mod.GivenCalibrationProvider(found)
        camera = provider.stored_camera_calibration(session, found.calibration_id)
    except ValueError as exc:
        raise ReplayError(str(exc)) from exc
    if camera is None:
        raise ReplayError(
            f"the camera calibration {found.calibration_id} of the session calibration "
            f"{found.session_calibration_id} is not in the store"
        )
    made = found.created_utc.strftime("%Y-%m-%d %H:%M:%S")
    return CalibrationChoice(
        CALIBRATION_REAL,
        provider,
        f"Calibration: real. The session calibration {found.session_calibration_id} (made {made} "
        f"UTC, {found.status}, {found.distance_m:.2f} m), given by hand, for each record that is "
        "analysed in this run. It is correct only if the unit did not move between it and the "
        "shots.",
        provider.by_hand,
    )


def _later_hint(
    session: SessionData, records: RecordSelection | None, calibration: str = CALIBRATION_AUTO
) -> str | None:
    """A line for the user if records have no session calibration that applies, but the session has
    one that can be used. None: nothing to tell. The line has the full command with the numbers of
    these records only: ``--session-calibration`` also replaces the good session calibration of a
    record. ``calibration``: the ``--calibration`` of this run."""
    cal_mod = importlib.import_module("flopshot.calibration.store")
    stored = cal_mod.load_session_calibrations(session.folder)
    usable = [s for s in stored if s.status != "fail"]
    if not usable:
        return None
    provider = cal_mod.RealCalibrationProvider()
    without: list[int] = []
    own: list[int] = []
    for ref in session.records:
        if ref.kind != names.SHOT:
            continue
        try:
            found, _ = provider.selection(session, read_shot(ref.path))
        except (OSError, FormatError, ValueError):
            continue
        if found is not None and found.status != "fail":
            own.append(ref.number)
        elif records is None or ref.number in records:
            without.append(ref.number)
    if not without:
        return None
    numbers = RecordSelection.of(without).text()
    real = "" if calibration == CALIBRATION_AUTO else f" --calibration {calibration}"
    text = (
        f"{len(without)} shot record(s) have no session calibration ({numbers}): none was made "
        f"before them, or the newest one before them failed. {usable[-1].session_calibration_id} "
        "can be used. If the unit did not move between it and these shots, give:\n"
        f'    {PROG} "{session.folder}" --records {numbers}{real} '
        "--session-calibration latest --force"
    )
    if own:
        text += (
            f"\nDo not leave out --records: {len(own)} other shot record(s) "
            f"({RecordSelection.of(own).text()}) would lose the session calibration that was made "
            "before them."
        )
    return text


def select_calibration(
    choice: str, session: SessionData, given: str | None = None
) -> CalibrationChoice:
    """The calibration source for ``--calibration`` (see the module text). ``given``: the text of
    ``--session-calibration``. ``ReplayError`` for ``synthetic`` on a session without the
    synthetic mark, and for a ``given`` that cannot be used."""
    if choice not in CALIBRATIONS:
        raise ValueError(f"unknown calibration {choice!r}: give {', '.join(CALIBRATIONS)}")
    if given is not None:
        return _given_calibration(choice, given, session)
    synthetic = session.info.synthetic is not None
    if choice == CALIBRATION_AUTO:
        if synthetic:
            # A synthetic session stays synthetic: the core writes ``calibration_id`` into each
            # session when a camera calibration is stored, also into a session played from the
            # generator. The real lens is not the lens of the synthetic images.
            choice = CALIBRATION_SYNTHETIC
        else:
            cal_mod = importlib.import_module("flopshot.calibration.store")
            has_real = bool(
                cal_mod.read_session_calibration_id(session.info.extra)
                or cal_mod.load_session_calibrations(session.folder)
            )
            choice = CALIBRATION_REAL if has_real else CALIBRATION_NONE
    if choice == CALIBRATION_REAL:
        cal_mod = importlib.import_module("flopshot.calibration.store")
        return CalibrationChoice(
            CALIBRATION_REAL,
            cal_mod.RealCalibrationProvider(),
            "Calibration: real. Host camera calibration and session fixture calibration.",
        )
    if choice == CALIBRATION_NONE:
        return CalibrationChoice(
            CALIBRATION_NONE,
            None,
            "Calibration: none. No camera calibration and no session calibration: the "
            "analysis gives no ball values (vision design, section 11.4).",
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


#: The summary names at most this many numbers of ``--records`` that are not in the session.
NOT_FOUND_NAMED = 5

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
    #: The record was not analysed again, and ``--force`` would do it.
    needs_force: bool = False


@dataclass(slots=True)
class ReplaySummary:
    """The result of a run on one session."""

    session: str
    calibration: CalibrationChoice
    versions: dict[str, str]
    lines: list[RecordLine] = field(default_factory=list)
    partial: int = 0
    #: The first numbers of the selection that are not in the session (at most
    #: ``NOT_FOUND_NAMED``), and the count of all of them.
    not_found: list[int] = field(default_factory=list)
    not_found_count: int = 0
    seconds: float = 0.0
    #: ``--session-calibration`` was given.
    given: bool = False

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
            text += f" Not in the session: {', '.join(str(n) for n in self.not_found)}"
            more = self.not_found_count - len(self.not_found)
            text += f" and {more} more ({self.not_found_count} in all)." if more > 0 else "."
        old = [line.number for line in self.lines if line.needs_force]
        if self.given and old:
            text += (
                f" THE GIVEN SESSION CALIBRATION WAS NOT USED for {len(old)} record(s) "
                f"({RecordSelection.of(old).text()}): they have a result already. Give --force to "
                "add a result with it."
            )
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
            "analysis writes no file into the record folder, also with --force"
        )
    if decision.action == LATER_FORMAT:
        return (
            f"not analysed again: {name} has a later format_version; a newer program wrote "
            "it, thus this program writes no file into the record folder, also with --force"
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
    """The work on one record. No exception goes out: an exception that the steps do not
    give as a failed result (for example a record folder that cannot be listed, or a result
    file that cannot be written) gives the outcome ``ERROR`` without a file, and the run
    continues with the next record."""
    try:
        return _analyse_one(
            data,
            ref,
            detector=detector,
            calibration=calibration,
            versions=versions,
            app=app,
            created_utc=created_utc,
            force=force,
        )
    except Exception as exc:
        log.debug("record %s: no result", ref.number, exc_info=True)
        return RecordLine(ref.number, ERROR, f"no result written: {type(exc).__name__}: {exc}")


def _analyse_one(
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
        return RecordLine(
            ref.number,
            SKIPPED,
            "; ".join([_skip_text(decision), *notes]),
            needs_force=decision.action in (UP_TO_DATE, NOT_KNOWN),
        )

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
            # The record line tells the error in one line; --debug shows the traceback.
            log.debug("the analysis of record %s stopped", ref.number, exc_info=True)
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
                obj = to_json(
                    result,
                    run,
                    ORIGIN,
                    record_number=rec.number,
                    session_id=rec.session_id,
                    created_utc=when,
                    app=app,
                    clock=rec.clock,
                    duration_ms=duration_ms,
                )
                if calibration.by_hand is not None and obj["session_calibration_id"] is not None:
                    obj["session_calibration_by_hand"] = calibration.by_hand(data, rec)
                return obj

    try:
        run, path = write_analysis_file(ref.path, build, check=True)
    except (OSError, ValueError) as exc:
        log.debug("the result of record %s cannot be written", ref.number, exc_info=True)
        return RecordLine(ref.number, ERROR, f"no result written: {type(exc).__name__}: {exc}")
    obj = build(run)
    why = {NEWER: " (newer analysis)", FORCED: " (forced)"}.get(decision.action, "")
    text = f"{path.name}{why}: " + (
        f"failed: {obj['error']}" if outcome == FAILED else _status_line(obj)
    )
    return RecordLine(ref.number, outcome, "; ".join([text, *notes]), path.name, run)


def run_replay(
    folder: Path,
    *,
    records: RecordSelection | Iterable[int] | None = None,
    detector: str = "classic",
    calibration: str = CALIBRATION_AUTO,
    session_calibration: str | None = None,
    force: bool = False,
    created_utc: str | None = None,
    progress: Progress | None = None,
) -> ReplaySummary:
    """Do the analysis on the shot records of the session ``folder`` and write the results
    (see the module text). ``records``: only these record numbers (None: all).
    ``session_calibration``: one session calibration for each record (``--session-calibration``).
    ``created_utc``: the time in ``created_utc`` of the results (None: the computer time when
    each result is complete). ``ReplayError`` if the session cannot be used."""
    say = progress or (lambda _text: None)
    folder = Path(folder)
    if records is not None and not isinstance(records, RecordSelection):
        records = RecordSelection.of(records)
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
        choice = select_calibration(calibration, data, session_calibration)
        det = DETECTORS[detector]()
        versions = current_versions(det)
        summary = ReplaySummary(
            folder.name,
            choice,
            versions,
            partial=len(data.partial),
            given=session_calibration is not None,
        )
        say(choice.note)
        if choice.name == CALIBRATION_REAL and session_calibration is None:
            hint = _later_hint(data, records, calibration)
            if hint is not None:
                say(hint)
        say(
            "Analysis {analysis_version}, settings {settings_version}, detector {detector} "
            "{detector_version}.".format(**versions)
        )
        app = AppInfo.current()
        present = {ref.number for ref in data.records}
        if records is not None:
            summary.not_found, summary.not_found_count = records.missing(present, NOT_FOUND_NAMED)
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


def _records(text: str) -> RecordSelection:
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
        help="auto: synthetic for a synthetic session, else real when calibrated, else none; "
        "real: host camera and session calibrations; synthetic: the perfect "
        "calibration of a synthetic session from truth.json (rig and geometry only); none: "
        "no calibration, thus no ball values (auto)",
    )
    p.add_argument(
        "--session-calibration",
        metavar="latest|ID|FILE",
        default=None,
        help="use this session calibration for each record, also one that was made after the "
        "shots: the newest usable one of the session (latest), an identifier of the session, or "
        "a file, also of another session. Only if the unit did not move between it and the "
        "shots, and only with the real calibration (the newest one before each record)",
    )
    p.add_argument(
        "--force",
        action="store_true",
        help="add a result also to a record that has a result of the same analysis, or a "
        "result whose versions cannot be compared (a new analysis_<n>.json; no file "
        "changes). Not when a result of a newer analysis or of a later format_version is "
        "there: then no file",
    )
    p.add_argument(
        "--utc",
        type=_utc,
        default=None,
        help="the time for created_utc of the results, ISO 8601 (the computer time)",
    )
    p.add_argument(
        "--debug",
        action="store_true",
        help="show the debug messages and the traceback of each error (without it: one "
        "line for each error)",
    )
    return p


def _log_handler(debug: bool) -> logging.Handler:
    """A handler on the root logger for the run: the warnings in one line each, or with
    ``--debug`` the debug messages and the tracebacks. Without a handler, Python prints each
    message of the level warning or more with its traceback (the last-resort handler)."""
    handler = logging.StreamHandler(sys.stderr)
    if debug:
        handler.setLevel(logging.DEBUG)
        handler.setFormatter(logging.Formatter("%(levelname)s %(name)s: %(message)s"))
    else:
        handler.setLevel(logging.WARNING)
        handler.setFormatter(_OneLineFormatter(f"{PROG}: %(levelname)s: %(message)s"))
    return handler


class _OneLineFormatter(logging.Formatter):
    """The message only, without a traceback."""

    def format(self, record: logging.LogRecord) -> str:
        record = logging.makeLogRecord(record.__dict__)
        record.exc_info = None
        record.exc_text = None
        record.stack_info = None
        return super().format(record)


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    root = logging.getLogger()
    handler = _log_handler(args.debug)
    old_level = root.level
    root.addHandler(handler)
    root.setLevel(logging.DEBUG if args.debug else logging.WARNING)
    try:
        summary = run_replay(
            args.session,
            records=args.records,
            detector=args.detector,
            calibration=args.calibration,
            session_calibration=args.session_calibration,
            force=args.force,
            created_utc=args.utc,
            progress=lambda line: print(line, flush=True),
        )
    except KeyboardInterrupt:
        # run_replay released the session lock; the files written so far stay.
        print(f"{PROG}: stopped (Ctrl-C). The results written so far stay.", file=sys.stderr)
        return EXIT_INTERRUPTED
    except ReplayError as exc:
        print(f"{PROG}: {exc}", file=sys.stderr)
        return EXIT_SESSION
    except ValueError as exc:
        print(f"{PROG}: {exc}", file=sys.stderr)
        return EXIT_BAD_ARGUMENT
    finally:
        root.removeHandler(handler)
        root.setLevel(old_level)
    print(summary.text())
    return EXIT_RECORD_ERROR if summary.errors else EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
