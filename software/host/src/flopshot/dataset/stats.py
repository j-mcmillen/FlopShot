"""Statistics of the sessions (issue #40): counts, the stage 3 counts, CSV and HTML report.

The stage 3 counts (attempts, ball images in a row, first-trigger complete sets, false
triggers) come from ``core.counts.SessionCounter``, the same code as the session row of the
main window. The records are given to it in the order of completion (``created_utc``), with
their current labels. Thus the counts of a finished session agree with the session row at
the end of the session (the session row counts only the records of one run of the app).

``detection_rate``: the attempts that the radar or the microphone started (shot attempts),
divided by all attempts (shot attempts and missed-shot records). None without attempts.

Synthetic sessions (shot record format, section 6.1) are kept apart: the statistics of a set
of records that has real records do not count the records of synthetic sessions
(``synthetic_excluded`` gives their number), unless ``include_synthetic`` is true. The
statistics of synthetic records only have ``synthetic`` true. ``stats_by_session`` gives one
``SessionStats`` for each session, so it never mixes them.

Shot data (issue #92, ``SessionStats.shot_data``, ``flopshot.dataset.analysis_index``): the
results of the shot records (ok, partial, failed, no result), the results from one camera,
and for each shot data key the number of measured and of estimated values and the mean and
the sample standard deviation (divisor n - 1) of the MEASURED values. The values keep the
units of the files (m/s, degrees, RPM). The same rule for synthetic sessions applies. All
shot records count, also the false triggers (as ``trigger_counts``).

Reference data (issue #144): ``reference_records`` counts the records (shots and missed shots) that
have reference data, and ``no_readings`` those of them with the mark "no reading".
"""

from __future__ import annotations

import csv
import io
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from flopshot.core.checks import CHECKS, REAL_SHOT_CHECKS
from flopshot.core.counts import SessionCounter
from flopshot.dataset.analysis_index import ShotDataStats, shot_data_stats
from flopshot.dataset.index import RecordSummary, folder_key
from flopshot.dataset.reference_index import reference_of
from flopshot.dataset.shotdata import KEY_NAMES
from flopshot.storage import names
from flopshot.storage.fileio import write_bytes_atomic
from flopshot.storage.model import (
    AppInfo,
    ControllerInfo,
    Labels,
    MissedRecord,
    ShotRecord,
)
from flopshot.storage.names import sanitise_name
from flopshot.storage.reference import NO_READING

#: The trigger sources in the order of the tables; "none": the ``shot`` record was lost.
TRIGGER_SOURCES = ("radar", "mic", "manual", "none")
REPORTS_DIR = "reports"


@dataclass(frozen=True, slots=True)
class SessionStats:
    """The statistics of one session (or of the records given to ``session_stats``).

    ``first_trigger_complete`` of ``first_trigger_window`` (the last 100 attempts or fewer):
    the shots with the trigger "radar" and the verdict "pass". ``ball_images_in_a_row``: as
    the session row (target 100). ``in_a_row_series``: the value after each attempt, for the
    chart of the report. ``trigger_counts`` and ``failed_check_counts`` count the shot records
    (all shots, also the false triggers). ``shot_data``: the shot data of the shot records
    (module text).
    """

    session_folder: Path | None
    session_name: str
    session_start_utc: str
    records: int
    shots: int
    missed: int
    attempts: int
    ball_images_in_a_row: int
    first_trigger_complete: int
    first_trigger_window: int
    false_triggers: int
    passed: int
    failed: int
    no_verdict: int
    detection_rate: float | None
    trigger_counts: Mapping[str, int] = field(default_factory=dict)
    failed_check_counts: Mapping[str, int] = field(default_factory=dict)
    bad_captures: int = 0
    real_shots: int = 0
    first_utc: str | None = None
    last_utc: str | None = None
    in_a_row_series: tuple[int, ...] = ()
    synthetic: bool = False
    synthetic_excluded: int = 0
    shot_data: ShotDataStats = ShotDataStats()
    reference_records: int = 0
    no_readings: int = 0


def _stand_in(r: RecordSummary, number: int) -> ShotRecord | MissedRecord:
    """A minimal record for ``SessionCounter.add``: number, kind, trigger, verdict, real shot
    and the reports. ``checks`` holds only what ``is_real_shot`` and the verdict read.

    ``number``: the position of the record in the list. The counter keeps the reports by
    record number, and the records of several sessions have the same numbers."""
    labels = Labels(false_trigger=r.false_trigger, bad_capture=r.bad_capture)
    controller = ControllerInfo(None, None, None, None)
    if r.kind == names.MISSED:
        return MissedRecord(
            number=number,
            session_id=r.session_id,
            created_utc=r.created_utc,
            app=AppInfo(""),
            controller=controller,
            clock=None,
            press_utc=r.created_utc,
            labels=labels,
        )
    checks: dict[str, Any] = {
        "verdict": r.verdict,
        "results": [{"name": n, "pass": r.real_shot} for n in REAL_SHOT_CHECKS],
    }
    return ShotRecord(
        number=number,
        session_id=r.session_id,
        created_utc=r.created_utc,
        app=AppInfo(""),
        controller=controller,
        trigger=r.trigger,
        clock=None,
        checks=checks,
        labels=labels,
    )


def split_synthetic(
    records: Iterable[RecordSummary], include_synthetic: bool = False
) -> tuple[list[RecordSummary], int]:
    """The records that the statistics count, and the number of synthetic records left out.

    If the records include a record of a real session, the records of synthetic sessions are
    left out (``include_synthetic`` false). Records of synthetic sessions only are counted.
    """
    records = list(records)
    real = [r for r in records if not getattr(r, "synthetic", False)]
    if include_synthetic or not real:
        return records, 0
    return real, len(records) - len(real)


def session_stats(
    records: Sequence[RecordSummary], *, include_synthetic: bool = False
) -> SessionStats:
    """The statistics of these records (normally all records of one session).

    The records of synthetic sessions are not counted with real records (module text).
    """
    counted, excluded = split_synthetic(records, include_synthetic)
    ordered = sorted(counted, key=lambda r: (r.created_utc, r.number))
    counter = SessionCounter()
    for position, r in enumerate(ordered, 1):
        counter.add(_stand_in(r, position))
    event = counter.event(0)
    # The value of "ball images in a row" after each attempt (the same rule as counts.py).
    series: list[int] = []
    row = 0
    for e in counter.attempts():
        good = not e.missed and e.real and not counter.bad_capture.get(e.number, False)
        row = row + 1 if good else 0
        series.append(row)
    shots = [r for r in ordered if r.kind == names.SHOT]
    triggers = Counter(r.trigger or "none" for r in shots)
    failed_checks = Counter(name for r in shots for name in r.failed_checks)
    missed = len(ordered) - len(shots)
    attempts = event.attempts
    folders = {folder_key(r.session_folder): r for r in ordered}
    if len(folders) == 1:
        first = next(iter(folders.values()))
        folder: Path | None = first.session_folder
        name, start = first.session_name, first.session_start_utc
    else:
        folder, name = None, f"{len(folders)} sessions"
        start = min((r.session_start_utc for r in ordered), default="")
    return SessionStats(
        session_folder=folder,
        session_name=name,
        session_start_utc=start,
        records=len(ordered),
        shots=len(shots),
        missed=missed,
        attempts=attempts,
        ball_images_in_a_row=event.ball_images_in_a_row,
        first_trigger_complete=event.first_trigger_complete,
        first_trigger_window=event.attempts_in_window,
        false_triggers=event.false_trigger_count,
        passed=sum(1 for r in shots if r.verdict == "pass"),
        failed=sum(1 for r in shots if r.verdict == "fail"),
        no_verdict=sum(1 for r in shots if r.verdict not in ("pass", "fail")),
        detection_rate=None if attempts == 0 else (attempts - event.missed) / attempts,
        trigger_counts=dict(triggers),
        failed_check_counts=dict(failed_checks),
        bad_captures=sum(1 for r in ordered if r.bad_capture),
        real_shots=sum(1 for r in shots if r.real_shot),
        first_utc=ordered[0].created_utc if ordered else None,
        last_utc=ordered[-1].created_utc if ordered else None,
        in_a_row_series=tuple(series),
        synthetic=bool(ordered) and all(getattr(r, "synthetic", False) for r in ordered),
        synthetic_excluded=excluded,
        shot_data=shot_data_stats(shots),
        reference_records=sum(1 for r in ordered if reference_of(r).has_data),
        no_readings=sum(1 for r in ordered if reference_of(r).reading == NO_READING),
    )


def stats_by_session(records: Iterable[RecordSummary]) -> list[SessionStats]:
    """One ``SessionStats`` for each session of the records, by session start."""
    groups: dict[str, list[RecordSummary]] = {}
    for r in records:
        groups.setdefault(folder_key(r.session_folder), []).append(r)
    out = [session_stats(g) for g in groups.values()]
    out.sort(key=lambda s: (s.session_start_utc, s.session_name))
    return out


# ---------------------------------------------------------------- CSV


def _ordered_keys(known: Sequence[str], found: Iterable[str]) -> list[str]:
    extra = sorted(set(found) - set(known))
    return [*known, *extra]


#: The CSV columns of the results: the shot records by ``result`` (``results_none``: no result
#: that can be read) and the results from one camera only.
RESULT_COLUMNS = (
    "results_ok",
    "results_partial",
    "results_failed",
    "results_none",
    "results_one_camera",
)
#: The CSV columns of each shot data key: ``<key>_measured`` and ``<key>_estimated`` (numbers
#: of values), ``<key>_mean`` and ``<key>_sd`` (of the measured values, in the unit of the
#: key; ``_sd`` is the sample standard deviation, divisor n - 1). Empty: not sufficient values.
KEY_COLUMN_ENDS = ("measured", "estimated", "mean", "sd")
SHOT_DATA_COLUMNS = (
    *RESULT_COLUMNS,
    *(f"{key}_{end}" for key in KEY_NAMES for end in KEY_COLUMN_ENDS),
)


def _csv_number(value: float | None) -> str:
    return "" if value is None else f"{value:.4f}"


def csv_columns(stats: Sequence[SessionStats]) -> list[str]:
    triggers = _ordered_keys(TRIGGER_SOURCES, (k for s in stats for k in s.trigger_counts))
    checks = _ordered_keys(
        [n for n, _ in CHECKS], (k for s in stats for k in s.failed_check_counts)
    )
    return [
        "session",
        "folder",
        "synthetic",
        "start_utc",
        "first_utc",
        "last_utc",
        "records",
        "shots",
        "missed",
        "attempts",
        "detection_rate",
        "pass",
        "fail",
        "no_verdict",
        "ball_images_in_a_row",
        "first_trigger_complete",
        "first_trigger_window",
        "false_triggers",
        "bad_captures",
        "real_shots",
        "reference_records",
        "no_readings",
        *(f"trigger_{t}" for t in triggers),
        *(f"failed_{c}" for c in checks),
        *SHOT_DATA_COLUMNS,
    ]


def csv_rows(stats: Sequence[SessionStats]) -> list[dict[str, Any]]:
    columns = csv_columns(stats)
    rows: list[dict[str, Any]] = []
    for s in stats:
        row: dict[str, Any] = {
            "session": s.session_name,
            "folder": "" if s.session_folder is None else s.session_folder.name,
            "synthetic": "yes" if s.synthetic else "no",
            "start_utc": s.session_start_utc,
            "first_utc": s.first_utc or "",
            "last_utc": s.last_utc or "",
            "records": s.records,
            "shots": s.shots,
            "missed": s.missed,
            "attempts": s.attempts,
            "detection_rate": "" if s.detection_rate is None else f"{s.detection_rate:.4f}",
            "pass": s.passed,
            "fail": s.failed,
            "no_verdict": s.no_verdict,
            "ball_images_in_a_row": s.ball_images_in_a_row,
            "first_trigger_complete": s.first_trigger_complete,
            "first_trigger_window": s.first_trigger_window,
            "false_triggers": s.false_triggers,
            "bad_captures": s.bad_captures,
            "real_shots": s.real_shots,
            "reference_records": s.reference_records,
            "no_readings": s.no_readings,
        }
        for col in columns:
            if col.startswith("trigger_"):
                row[col] = s.trigger_counts.get(col.removeprefix("trigger_"), 0)
            elif col.startswith("failed_"):
                row[col] = s.failed_check_counts.get(col.removeprefix("failed_"), 0)
        data = s.shot_data
        row.update(
            results_ok=data.results_ok,
            results_partial=data.results_partial,
            results_failed=data.results_failed,
            results_none=data.results_none,
            results_one_camera=data.one_camera,
        )
        for k in data.keys:
            row[f"{k.key}_measured"] = k.measured
            row[f"{k.key}_estimated"] = k.estimated
            row[f"{k.key}_mean"] = _csv_number(k.mean)
            row[f"{k.key}_sd"] = _csv_number(k.sd)
        rows.append(row)
    return rows


#: The first characters of a cell that a spreadsheet program reads as a formula.
FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def csv_cell(value: Any) -> Any:
    """A text that a spreadsheet program could read as a formula gets a leading ``'``
    (a session name such as ``=HYPERLINK(...)``). Numbers stay numbers."""
    if isinstance(value, str) and value.startswith(FORMULA_START):
        return "'" + value
    return value


def write_csv(stats: Sequence[SessionStats], path: Path) -> Path:
    """One row for each session (UTF-8 with a byte order mark, so that Excel reads the
    characters correctly; comma; a header line). Returns the path."""
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=csv_columns(stats), lineterminator="\n")
    writer.writeheader()
    writer.writerows({k: csv_cell(v) for k, v in row.items()} for row in csv_rows(stats))
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    write_bytes_atomic(path, buffer.getvalue().encode("utf-8-sig"), budget_s=5.0)
    return path


# ---------------------------------------------------------------- HTML report


def default_report_path(
    data_root: Path, stats: Sequence[SessionStats], now: datetime | None = None
) -> Path:
    """``<data root>/reports/<date>_<name>.html``: the local date of today, and the session
    name (one session) or ``<n>-sessions``. ``-2``, ``-3`` ... if the file exists."""
    day = (now or datetime.now()).strftime("%Y-%m-%d")
    name = sanitise_name(stats[0].session_name) if len(stats) == 1 else f"{len(stats)}-sessions"
    folder = Path(data_root) / REPORTS_DIR
    path = folder / f"{day}_{name}.html"
    k = 2
    while path.exists():
        path = folder / f"{day}_{name}-{k}.html"
        k += 1
    return path


def write_report(
    stats: Sequence[SessionStats],
    records: Sequence[RecordSummary],
    path: Path | None = None,
    *,
    title: str | None = None,
) -> Path:
    """One self-contained HTML page (inline CSS and SVG charts, no scripts, no other file).

    ``path`` None: ``default_report_path`` in the data root of the records (the folder
    above the first session folder). Returns the path of the page.
    """
    from flopshot.dataset.report import build_report

    if path is None:
        if not records:
            raise ValueError("no records: give the path of the report")
        path = default_report_path(records[0].session_folder.parent, stats)
    path = Path(path)
    html = build_report(stats, records, title=title)
    path.parent.mkdir(parents=True, exist_ok=True)
    write_bytes_atomic(path, html.encode("utf-8"), budget_s=5.0)
    return path
