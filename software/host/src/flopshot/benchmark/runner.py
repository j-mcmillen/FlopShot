"""The benchmark run: read the sessions, do the analysis on each record, compare with the truth,
write the results (vision-design.md sections 4.2 and 12.5; shot record format, section 12.2).

- The sessions are read with ``flopshot.storage.reader``. The ``.partial`` folders are ignored.
  Only shot records are used: a missed-shot record has no images and no truth.
- A session that is not synthetic (no synthetic mark, shot record format section 6.1) is
  refused, unless the run makes a copy of it first (``copy_to``). The copy is not marked: a
  later run on the copy must copy it again.
- The result files (``analysis.json`` or ``analysis_<n>.json``, ``origin`` ``"benchmark"``)
  go only into a synthetic session or into a copy. The run takes the session lock while it
  writes, as the replay tool does (shot record format, section 12.2).
- The analysis gets no truth. The benchmark reads ``truth.json`` itself.
"""

from __future__ import annotations

import logging
import re
import shutil
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from flopshot.benchmark.compare import (
    CentreRow,
    RecordOutcome,
    ShotRow,
    compare_centres,
    compare_record,
    contact_images,
)
from flopshot.benchmark.interface import (
    EMPTY_ERROR,
    Analysis,
    centre_floor,
    flag_names,
    result_versions,
    value_of,
)
from flopshot.benchmark.resultfile import analysis_object
from flopshot.benchmark.targets import SHOT_KEYS
from flopshot.storage import names
from flopshot.storage.events import utc_now
from flopshot.storage.lock import LOCK_FILE, SessionInUseError, SessionLock
from flopshot.storage.model import AppInfo
from flopshot.storage.reader import FormatError, SessionData, read_session, read_shot
from flopshot.storage.results import write_analysis_file
from flopshot.synth.truth import read_truth

log = logging.getLogger(__name__)

ORIGIN = "benchmark"


class BenchmarkError(RuntimeError):
    """The benchmark cannot use a session (the reason is in the text)."""


# ---------------------------------------------------------------- the record selection


def parse_records(text: str) -> frozenset[int]:
    """``"3-10"``, ``"5"`` or ``"1,4,7-9"``: the record numbers. ``ValueError`` if bad."""
    out: set[int] = set()
    for part in text.split(","):
        part = part.strip()
        m = re.fullmatch(r"(\d+)(?:-(\d+))?", part)
        if m is None:
            raise ValueError(f"bad record selection {text!r}: give for example 3-10 or 1,4,7-9")
        lo = int(m.group(1))
        hi = int(m.group(2)) if m.group(2) else lo
        if lo < 1 or hi < lo:
            raise ValueError(f"bad record range {part!r}")
        out.update(range(lo, hi + 1))
    return frozenset(out)


# ---------------------------------------------------------------- sessions


@dataclass(slots=True)
class SessionSummary:
    """One session of the run, for the report."""

    name: str
    session_id: str
    set_name: str
    synthetic: dict[str, Any] | None
    copied: bool
    records: int = 0
    used: int = 0
    skipped: list[str] = field(default_factory=list)
    partial: int = 0
    missed: int = 0
    written: int = 0
    generator: str = ""
    distances: list[str] = field(default_factory=list)


def set_name_of(data: SessionData) -> str:
    """The set name of a session: the text ``set`` of the synthetic mark if it is there (the
    shot sets of task V2-T4), else the session name."""
    mark = data.info.synthetic or {}
    name = mark.get("set")
    if isinstance(name, str) and name.strip():
        return name.strip()
    return data.info.name


def _ignore_copy(folder: str, entries: list[str]) -> set[str]:
    return {
        e
        for e in entries
        if e == LOCK_FILE or e.endswith(".tmp") or e.endswith(names.PARTIAL_SUFFIX)
    }


def copy_session(folder: Path, copy_to: Path) -> Path:
    """Copy a session folder into ``copy_to`` (a new folder of the same name). The lock file,
    temporary files and ``.partial`` folders are not copied. The run holds the lock of the
    source while it copies, so that it does not copy a session that an app writes."""
    folder = Path(folder)
    target = Path(copy_to) / folder.name
    if target.exists():
        raise BenchmarkError(f"{target} exists: give an empty folder for the copies")
    Path(copy_to).mkdir(parents=True, exist_ok=True)
    try:
        lock = SessionLock.acquire(folder)
    except SessionInUseError as exc:
        raise BenchmarkError(str(exc)) from exc
    try:
        shutil.copytree(folder, target, ignore=_ignore_copy)
    finally:
        lock.release()
    return target


# ---------------------------------------------------------------- the run


@dataclass(slots=True)
class BenchmarkRun:
    """The result of a run: everything that the report needs."""

    analysis: Analysis
    sessions: list[SessionSummary]
    outcomes: list[RecordOutcome]
    rows: list[ShotRow]
    centres: list[CentreRow]
    unmatched_centres: int
    versions: dict[tuple[str, str, str, str], int]
    write_results: bool
    written: int
    #: The time of the analysis of each record (the call ``analysis.analyse``), in milliseconds,
    #: by the folder name of the session and the record number: the ``duration_ms`` of a result
    #: file. It is not in an outcome: no report of a run shows it if it does not ask for it.
    durations_ms: dict[tuple[str, int], int] = field(default_factory=dict)

    @property
    def contact_images(self) -> int:
        """The ball images of the truth in the contact phase of the club (shot record format
        section 13.2, ``in_contact``), all the records."""
        return sum(contact_images(o.truth) for o in self.outcomes)

    @property
    def set_names(self) -> list[str]:
        return sorted({o.set_name for o in self.outcomes})


Progress = Callable[[str], None]


def _version_key(v: dict[str, str]) -> tuple[str, str, str, str]:
    return (v["analysis_version"], v["settings_version"], v["detector"], v["detector_version"])


def run_benchmark(
    sessions: Sequence[Path],
    analysis: Analysis,
    *,
    records: frozenset[int] | None = None,
    write_results: bool | None = None,
    copy_to: Path | None = None,
    created_utc: str | None = None,
    progress: Progress | None = None,
) -> BenchmarkRun:
    """Run the benchmark on the session folders.

    ``write_results``: None writes result files for a real analysis and not for the empty
    analysis. ``copy_to``: copy each session into this folder first and use the copy.
    ``created_utc``: the time in ``created_utc`` of the result files (else the computer time).
    ``BenchmarkError`` for a session that the benchmark must not use.
    """
    write = (not analysis.empty) if write_results is None else bool(write_results)
    say = progress or (lambda _text: None)
    app = AppInfo.current()
    summaries: list[SessionSummary] = []
    outcomes: list[RecordOutcome] = []
    rows: list[ShotRow] = []
    centres: list[CentreRow] = []
    unmatched = 0
    versions: dict[tuple[str, str, str, str], int] = {}
    written = 0
    durations_ms: dict[tuple[str, int], int] = {}
    seen: set[str] = set()

    for given in sessions:
        folder = Path(given)
        if not (folder / names.SESSION_JSON).is_file():
            raise BenchmarkError(f"{folder}: not a session folder (no {names.SESSION_JSON})")
        if folder.name.endswith(names.PARTIAL_SUFFIX):
            raise BenchmarkError(f"{folder}: a .partial folder is not a session")
        copied = False
        if copy_to is not None:
            folder = copy_session(folder, copy_to)
            copied = True
        try:
            data = read_session(folder)
        except (OSError, FormatError) as exc:
            raise BenchmarkError(f"{folder}: cannot read the session: {exc}") from exc
        if data.info.synthetic is None and not copied:
            raise BenchmarkError(
                f"{folder.name}: not a synthetic session. The benchmark uses only synthetic "
                "sessions or copies: give --copy-to to make a copy first."
            )
        if folder.name in seen:
            raise BenchmarkError(f"{folder.name}: the same session folder name is given twice")
        seen.add(folder.name)
        mark = data.info.synthetic or {}
        summary = SessionSummary(
            name=folder.name,
            session_id=data.info.session_id,
            set_name=set_name_of(data),
            synthetic=data.info.synthetic,
            copied=copied,
            partial=len(data.partial),
            generator=" ".join(
                str(mark[k]) for k in ("generator", "version") if mark.get(k) is not None
            ),
        )
        summaries.append(summary)
        lock: SessionLock | None = None
        if write:
            try:
                lock = SessionLock.acquire(folder)
            except SessionInUseError as exc:
                raise BenchmarkError(str(exc)) from exc
        try:
            for ref in data.records:
                if records is not None and ref.number not in records:
                    continue
                if ref.kind != names.SHOT:
                    summary.missed += 1
                    continue
                summary.records += 1
                outcome, note, extra = _one_record(data, ref.path, ref.number, summary, analysis)
                if outcome is None:
                    summary.skipped.append(f"record {ref.number}: {note}")
                    say(f"{folder.name} record {ref.number:04d}: skipped: {note}")
                    continue
                summary.used += 1
                outcomes.append(outcome)
                if extra.duration_ms is not None:
                    durations_ms[(outcome.session, outcome.record)] = extra.duration_ms
                rows.extend(compare_record(outcome))
                c_rows, c_unmatched = compare_centres(outcome)
                centres.extend(c_rows)
                unmatched += c_unmatched
                key = _version_key(
                    dict(analysis.versions)
                    if outcome.result is None
                    else result_versions(outcome.result)
                )
                versions[key] = versions.get(key, 0) + 1
                if outcome.distance_group not in summary.distances:
                    summary.distances.append(outcome.distance_group)
                if write:
                    _write_result(ref.path, outcome, extra, analysis, app, created_utc)
                    summary.written += 1
                    written += 1
                say(_line(folder.name, outcome))
        finally:
            if lock is not None:
                lock.release()
        summary.distances.sort()

    return BenchmarkRun(
        analysis=analysis,
        sessions=summaries,
        outcomes=outcomes,
        rows=rows,
        centres=centres,
        unmatched_centres=unmatched,
        versions=versions,
        write_results=write,
        written=written,
        durations_ms=durations_ms,
    )


@dataclass(slots=True)
class _Extra:
    """What the analysis run gives besides the outcome, for the result file."""

    inp: Any = None
    duration_ms: int | None = None


def _one_record(
    data: SessionData,
    record_dir: Path,
    number: int,
    summary: SessionSummary,
    analysis: Analysis,
) -> tuple[RecordOutcome | None, str, _Extra]:
    try:
        truth = read_truth(record_dir)
    except FileNotFoundError:
        return None, "no truth.json", _Extra()
    except (OSError, ValueError) as exc:
        return None, f"cannot read truth.json: {exc}", _Extra()
    try:
        record = read_shot(record_dir, load_images=analysis.needs_images)
    except (OSError, FormatError) as exc:
        return None, f"cannot read the record: {exc}", _Extra()
    inp = analysis.make_input(data, record_dir, record)
    error: str | None = None
    result: Any = None
    start = time.perf_counter()
    try:
        result = analysis.analyse(inp, None)
    except Exception as exc:  # vision-design.md section 4.3: the caller catches it
        log.exception("the analysis of record %s of %s stopped", number, summary.name)
        error = f"{type(exc).__name__}: {exc}"
    duration_ms = round((time.perf_counter() - start) * 1000)
    distance = (truth.get("geometry") or {}).get("distance_m")
    labels = record.labels
    outcome = RecordOutcome(
        set_name=summary.set_name,
        session=summary.name,
        session_id=summary.session_id,
        record=number,
        club=labels.club if labels is not None else None,
        distance_m=float(distance) if isinstance(distance, int | float) else None,
        truth=truth,
        result=result,
        error=error,
        floor_px=centre_floor(inp),
    )
    return outcome, "", _Extra(inp=inp, duration_ms=duration_ms)


def _write_result(
    record_dir: Path,
    outcome: RecordOutcome,
    extra: _Extra,
    analysis: Analysis,
    app: AppInfo,
    created_utc: str | None,
) -> None:
    record = getattr(extra.inp, "record", None)
    if record is None:
        record = read_shot(record_dir)
    error = outcome.error
    if outcome.result is not None and analysis.empty:
        error = EMPTY_ERROR
    when = created_utc or utc_now()

    def build(run: int) -> dict[str, Any]:
        return analysis_object(
            outcome.result,
            run=run,
            origin=ORIGIN,
            record=record,
            created_utc=when,
            app=app,
            radar=getattr(outcome.result, "radar", None),
            duration_ms=extra.duration_ms,
            error=error,
            versions=analysis.versions,
        )

    write_analysis_file(record_dir, build)


def _line(session: str, o: RecordOutcome) -> str:
    """A summary line for each record, as the command of vision-design.md section 12.4."""
    if o.result is None:
        return f"{session} record {o.record:04d}: failed: {o.error}"
    status = ", ".join(f"{k} {value_of(o.result, k).status}" for k in SHOT_KEYS)
    flags = " ".join(flag_names(o.result)) or "none"
    return f"{session} record {o.record:04d}: {status}; flags: {flags}"


__all__ = [
    "ORIGIN",
    "BenchmarkError",
    "BenchmarkRun",
    "SessionSummary",
    "copy_session",
    "parse_records",
    "run_benchmark",
    "set_name_of",
]
