"""The command ``flopshot-compare``: the comparison of the images and the radar (task V6-T4,
issue #97; vision-design.md section 12.7).

    flopshot-compare SESSION [SESSION ...] [--out DIR] [--mic-distance-m M] [--utc TEXT]

The command reads recorded and analysed sessions from the disk and writes a report: two CSV
files and one HTML file. It compares, for each shot record:

- the club speed and the ball speed from the images (``shot`` of the analysis result) with the
  speeds from the radar (``radar``), and the differences of the analysis (``comparison``);
- the impact time from the images (``times.impact_us``) with the microphone time (``mic_us`` of
  the controller record minus the sound delay) and with the radar detection (``radar_us``).

What it reads (only files on the disk):

- ``session.json`` and the list of the records (``flopshot.storage.reader.read_session``). It
  ignores the ``.partial`` folders and the missed-shot records.
- ``shot.json`` of each shot record (``read_shot``): ``mic_us`` and ``radar_us`` of the
  controller record and the flash times of the frames.
- The best analysis result of each shot record (``flopshot.storage.results.best_result``, shot
  record format section 12.2): the result with the highest ``analysis_version``, then the
  highest ``run``. The command checks it with ``check_analysis_object``: a result that does not
  agree with the format is not used. The next file then counts, and the note tells it.

- The session calibrations of the session, for the distance to the microphone
  (``flopshot.dataset.mic_distance``).

It calls no analysis step and reads no ``truth.json``. It calculates only the columns of the rules
below. It never writes into a session folder: the default report folder is ``./comparison``,
and ``--out`` in a session folder is refused (the hashes of the synthetic shot sets depend on
the files of the session).

Column rules of ``comparison_shots.csv``:

- ``mic_distance_m`` and ``mic_distance_source``: the distance from the ball to the microphone and
  where it comes from (``flopshot.dataset.mic_distance``): ``given`` (``--mic-distance-m``), else
  ``session_calibration`` (the distance of the session calibration that applies to the record, as
  in the analysis), else ``default`` (1.0 m, not a measured distance).
- ``sound_delay_us`` = ``mic_distance_m`` / the speed of sound (343 m/s), in us.
- ``mic_impact_us`` = ``mic_us`` - ``sound_delay_us``.
- ``mic_difference_us`` = ``times.mic_difference_us`` of the analysis result. If it is null:
  ``impact_us`` - ``mic_impact_us``, when the two values are known. When the value of the
  analysis is used, the note tells it (``NOTE_MIC_FROM_ANALYSIS``).
- ``radar_lead_us`` = ``impact_us`` - ``radar_us``. A positive value: the radar detection is
  before the impact. ``radar_us`` is the end of the last radar block of the detection (steps of
  about 5 ms): the value is the lead of the trigger, not a second impact time.
- ``first_flash_us`` = the smallest flash start of the frames of ``shot.json``.
- An empty cell is a value that is not known. A number has 6 significant digits, except a
  controller time (``TIME_COLUMNS``: ``launch_us``, ``impact_us``, ``mic_us``,
  ``mic_impact_us``, ``radar_us``, ``first_flash_us``), which has its full value to 0.1 us.
- A note of a file that cannot be read has the file name and the type of the error only (no
  path). The CSV files are UTF-8 with a byte order mark, as ``dataset.stats.write_csv``.

Summary: the statistics of ``radar_club_difference`` and ``radar_ball_difference`` use only
the rows whose image value has the status "measured" (as the benchmark). ``n_estimated`` gives
the rows with an "estimated" image value that are left out.

Exit status (the same values as ``flopshot-analyse``): 0 when each shot record has an analysis
result that can be read; 1 when the files are written, but a shot record has no result that can
be read (or the files cannot be written); 2 for a bad argument; 3 when a session folder cannot
be read.
"""

from __future__ import annotations

import argparse
import contextlib
import html
import math
import sys
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import astuple, dataclass, field, fields
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np

from flopshot import __version__
from flopshot.core.checks import SPEED_OF_SOUND_M_S
from flopshot.core.config import MIC_DISTANCE_M
from flopshot.dataset.analysis_index import result_notes, unusable_note
from flopshot.dataset.csv_text import TIME_COLUMNS, csv_text, fmt, fmt_time
from flopshot.dataset.mic_distance import MicDistance, MicDistances, distances_text
from flopshot.storage import names
from flopshot.storage.fileio import write_bytes_atomic
from flopshot.storage.model import ShotRecord
from flopshot.storage.reader import FormatError, RecordRef, SessionData, read_session, read_shot
from flopshot.storage.results import (
    ResultFile,
    best_result,
    check_analysis_object,
)

PROG = "flopshot-compare"
DEFAULT_OUT = Path("comparison")
SHOTS_CSV = "comparison_shots.csv"
SUMMARY_CSV = "comparison_summary.csv"
REPORT_HTML = "comparison.html"

EXIT_OK = 0
EXIT_NO_RESULT = 1
EXIT_BAD_ARGUMENT = 2
EXIT_SESSION = 3

ALL = "all"
"""The value of the column ``session`` of the summary rows of all sessions."""

QUANTITIES = (
    "radar_club_difference",
    "radar_ball_difference",
    "mic_difference_us",
    "radar_lead_us",
)
"""The quantities of ``comparison_summary.csv``, in this sequence."""

SUMMARY_COLUMNS = (
    "session",
    "shots",
    "with_result",
    "quantity",
    "n",
    "n_estimated",
    "mean",
    "sd",
    "median",
    "p95_abs",
    "min",
    "max",
)

#: The notes of the column ``note``.
NOTE_NO_RESULT = "no analysis result"
NOTE_RADAR_NONE = "radar none"
NOTE_CLUB_NONE = "club speed none"
NOTE_MIC_FROM_ANALYSIS = "mic_difference_us from the analysis file, not calculated by the report"
"""``times.mic_difference_us`` of the result is used: the analysis used its own sound delay,
thus ``impact_us`` - ``mic_impact_us`` of the row can be a different number."""

#: The quantities of the summary that compare an image value, and the status column of that
#: image value. Only the rows with a measured image value count (as in the benchmark).
IMAGE_STATUS = {
    "radar_club_difference": "club_speed_status",
    "radar_ball_difference": "ball_speed_status",
}

_CAMERA_NAMES = {"a": "camera A", "b": "camera B"}


class CompareError(RuntimeError):
    """A session folder cannot be read (the reason is in the text)."""


# ---------------------------------------------------------------- one shot record


@dataclass(frozen=True, slots=True)
class ShotRow:
    """One row of ``comparison_shots.csv``. The fields are the columns, in their sequence.
    ``None`` is a value that is not known (an empty cell)."""

    session: str
    record: int
    analysis_file: str = ""
    analysis_version: str = ""
    result: str = ""
    club_speed_mps: float | None = None
    club_speed_sigma_mps: float | None = None
    club_speed_status: str = ""
    club_speed_method: str = ""
    radar_club_speed_mps: float | None = None
    radar_club_speed_status: str = ""
    radar_club_difference: float | None = None
    ball_speed_mps: float | None = None
    ball_speed_status: str = ""
    radar_ball_speed_mps: float | None = None
    radar_ball_speed_status: str = ""
    radar_ball_difference: float | None = None
    launch_us: float | None = None
    impact_us: float | None = None
    mic_us: float | None = None
    mic_distance_m: float | None = None
    mic_distance_source: str = ""
    sound_delay_us: float | None = None
    mic_impact_us: float | None = None
    mic_difference_us: float | None = None
    radar_us: float | None = None
    radar_lead_us: float | None = None
    first_flash_us: float | None = None
    note: str = ""

    @property
    def has_result(self) -> bool:
        """True if the record has an analysis result that can be read."""
        return bool(self.analysis_file)


SHOT_COLUMNS = tuple(f.name for f in fields(ShotRow))
"""The columns of ``comparison_shots.csv``, in their sequence."""


def sound_delay_us(mic_distance_m: float) -> float:
    """The time of the sound from the ball to the microphone, in us."""
    return mic_distance_m / SPEED_OF_SOUND_M_S * 1e6


def _num(v: Any) -> float | None:
    """A finite number, else None (a bool is not a number)."""
    if isinstance(v, bool) or not isinstance(v, int | float):
        return None
    f = float(v)
    return f if math.isfinite(f) else None


def _value_object(data: Mapping[str, Any], section: str, key: str) -> Mapping[str, Any]:
    part = data.get(section)
    obj = part.get(key) if isinstance(part, Mapping) else None
    return obj if isinstance(obj, Mapping) else {}


def _image_club(data: Mapping[str, Any]) -> Mapping[str, Any]:
    """The club speed of the images. ``shot.club_speed_mps`` is a fusion with the radar since
    analysis 0.20.0: its input is in ``club_speed_sources`` (shot record format, section 12.7).
    The status stays that of the shot; ``none`` without a speed from the images."""
    club = _value_object(data, "shot", "club_speed_mps")
    if not isinstance(data.get("club_speed_sources"), Mapping) or club.get("status") == "none":
        return club
    images = _value_object(data, "club_speed_sources", "images")
    return {**images, "status": club.get("status") if images else "none"}


def _text(v: Any) -> str:
    return v if isinstance(v, str) else ""


class _NotInFormat(ValueError):
    """The result does not agree with the format. The text has no path."""


def _check_format(file: ResultFile) -> None:
    """The check of the report for ``best_result``: the full check of the fields."""
    problems = check_analysis_object(file.data)
    if problems:
        more = f" (and {len(problems) - 1} more)" if len(problems) > 1 else ""
        raise _NotInFormat(f"{problems[0]}{more}")


def _refused_note(file: ResultFile) -> str:
    if isinstance(file.error, _NotInFormat):
        return f"{file.path.name} does not agree with the format: {file.error}"
    return unusable_note(file)


def _best(record_dir: Path) -> tuple[ResultFile | None, list[str]]:
    """The best analysis result of the record (section 12.2) that agrees with the format, and
    the notes of the files that do not count."""
    best = best_result(record_dir, _check_format)
    notes = result_notes(best, _refused_note)
    if best.file is None:
        notes.insert(0, NOTE_NO_RESULT)
    return best.file, notes


def _shot_times(
    ref: RecordRef,
) -> tuple[ShotRecord | None, float | None, float | None, float | None, str]:
    """The record of ``shot.json``, its ``mic_us``, its ``radar_us``, its first flash start, and a
    note if the file cannot be read."""
    try:
        record = read_shot(ref.path)
    except (OSError, FormatError, ValueError) as exc:
        return None, None, None, None, f"shot.json cannot be read ({type(exc).__name__})"
    rec = record.controller_record if isinstance(record.controller_record, Mapping) else {}
    starts = [
        float(t)
        for cam in record.cameras.values()
        for frame in cam.frames
        if isinstance(frame.flash_us, list)
        for t in frame.flash_us
        if _num(t) is not None
    ]
    first = min(starts) if starts else None
    return record, _num(rec.get("mic_us")), _num(rec.get("radar_us")), first, ""


def _club_note(data: Mapping[str, Any]) -> str:
    cams = data.get("cameras")
    texts = []
    if isinstance(cams, Mapping):
        for cam, name in _CAMERA_NAMES.items():
            one = cams.get(cam)
            text = _text(one.get("text")).strip() if isinstance(one, Mapping) else ""
            if text:
                texts.append(f"{name}: {text}")
    return f"{NOTE_CLUB_NONE}: {' '.join(texts)}" if texts else NOTE_CLUB_NONE


def shot_row(session: str, ref: RecordRef, *, distances: MicDistances) -> ShotRow:
    """The row of one shot record (see the column rules in the module text). ``distances``: of the
    session of the record."""
    chosen, notes = _best(ref.path)
    record, mic_us, radar_us, first_flash, shot_note = _shot_times(ref)
    if shot_note:
        notes.append(shot_note)
    distance = distances.of(record)
    delay = sound_delay_us(distance.metres)
    mic_impact = None if mic_us is None else mic_us - delay
    values: dict[str, Any] = {}
    impact = None
    mic_difference = None
    if chosen is not None:
        data = chosen.data or {}
        club = _image_club(data)
        ball = _value_object(data, "shot", "ball_speed_mps")
        radar_club = _value_object(data, "radar", "club_speed_mps")
        radar_ball = _value_object(data, "radar", "ball_speed_mps")
        comparison = data.get("comparison") if isinstance(data.get("comparison"), Mapping) else {}
        times = data.get("times") if isinstance(data.get("times"), Mapping) else {}
        impact = _num(times.get("impact_us"))
        mic_difference = _num(times.get("mic_difference_us"))
        values = {
            "analysis_file": chosen.path.name,
            "analysis_version": _text(data.get("analysis_version")),
            "result": _text(data.get("result")),
            "club_speed_mps": _num(club.get("value")),
            "club_speed_sigma_mps": _num(club.get("uncertainty")),
            "club_speed_status": _text(club.get("status")),
            "club_speed_method": _text(club.get("method")),
            "radar_club_speed_mps": _num(radar_club.get("value")),
            "radar_club_speed_status": _text(radar_club.get("status")),
            "radar_club_difference": _num(comparison.get("radar_club_difference")),
            "ball_speed_mps": _num(ball.get("value")),
            "ball_speed_status": _text(ball.get("status")),
            "radar_ball_speed_mps": _num(radar_ball.get("value")),
            "radar_ball_speed_status": _text(radar_ball.get("status")),
            "radar_ball_difference": _num(comparison.get("radar_ball_difference")),
            "launch_us": _num(times.get("launch_us")),
            "impact_us": impact,
        }
        if values["radar_club_speed_status"] == "none" and values["radar_ball_speed_status"] == (
            "none"
        ):
            notes.append(NOTE_RADAR_NONE)
        if values["club_speed_status"] == "none":
            notes.append(_club_note(data))
    if mic_difference is not None:
        notes.append(NOTE_MIC_FROM_ANALYSIS)
    elif impact is not None and mic_impact is not None:
        mic_difference = impact - mic_impact
    return ShotRow(
        session=session,
        record=ref.number,
        **values,
        mic_us=mic_us,
        mic_distance_m=distance.metres,
        mic_distance_source=distance.source,
        sound_delay_us=delay,
        mic_impact_us=mic_impact,
        mic_difference_us=mic_difference,
        radar_us=radar_us,
        radar_lead_us=None if impact is None or radar_us is None else impact - radar_us,
        first_flash_us=first_flash,
        note="; ".join(notes),
    )


# ---------------------------------------------------------------- sessions


@dataclass(slots=True)
class SessionRows:
    """The rows of one session."""

    name: str
    synthetic: bool
    rows: list[ShotRow] = field(default_factory=list)
    partial: int = 0
    missed: int = 0

    @property
    def with_result(self) -> int:
        return sum(1 for r in self.rows if r.has_result)


def read_sessions(folders: Iterable[Path]) -> list[SessionData]:
    """The sessions, sorted by the folder name. ``CompareError`` if a folder cannot be read."""
    out: list[SessionData] = []
    for folder in folders:
        folder = Path(folder)
        if folder.name.endswith(names.PARTIAL_SUFFIX):
            raise CompareError(f"{folder}: a .partial folder is not a session")
        if not (folder / names.SESSION_JSON).is_file():
            raise CompareError(f"{folder}: not a session folder (no {names.SESSION_JSON})")
        try:
            out.append(read_session(folder))
        except (OSError, FormatError, ValueError) as exc:
            raise CompareError(f"{folder}: cannot read the session: {exc}") from exc
    out.sort(key=lambda s: s.folder.name)
    return out


def session_rows(data: SessionData, *, mic_distance_m: float | None = None) -> SessionRows:
    """The rows of the shot records of one session, in the sequence of the record number.
    ``mic_distance_m``: the distance to the microphone for all the records. None: that of the
    session calibration of each record, else the default (``MicDistances``)."""
    distances = MicDistances(data, mic_distance_m)
    out = SessionRows(data.folder.name, data.info.synthetic is not None, partial=len(data.partial))
    for ref in sorted(data.records, key=lambda r: r.number):
        if ref.kind != names.SHOT:
            out.missed += 1
            continue
        out.rows.append(shot_row(data.folder.name, ref, distances=distances))
    return out


# ---------------------------------------------------------------- summary


@dataclass(frozen=True, slots=True)
class SummaryRow:
    """One row of ``comparison_summary.csv``."""

    session: str
    shots: int
    with_result: int
    quantity: str
    n: int
    #: The rows with a value whose image value is "estimated": they are not in the statistics
    #: (only for ``radar_club_difference`` and ``radar_ball_difference``; else 0).
    n_estimated: int = 0
    mean: float | None = None
    #: The sample standard deviation (n - 1). None for fewer than 2 values.
    sd: float | None = None
    median: float | None = None
    #: The 95th percentile of the absolute values (linear interpolation).
    p95_abs: float | None = None
    min: float | None = None
    max: float | None = None


def summary_row(
    session: str,
    shots: int,
    with_result: int,
    quantity: str,
    values: Sequence[float],
    n_estimated: int = 0,
) -> SummaryRow:
    a = np.asarray(values, dtype=np.float64)
    if a.size == 0:
        return SummaryRow(session, shots, with_result, quantity, 0, n_estimated)
    lo, hi = float(a.min()), float(a.max())
    equal = lo == hi  # exact statistics (no rounding residue such as an SD of 3e-18)
    return SummaryRow(
        session,
        shots,
        with_result,
        quantity,
        int(a.size),
        n_estimated,
        mean=lo if equal else float(a.mean()),
        sd=None if a.size < 2 else (0.0 if equal else float(a.std(ddof=1))),
        median=lo if equal else float(np.median(a)),
        p95_abs=float(np.percentile(np.abs(a), 95)),
        min=lo,
        max=hi,
    )


def _quantity(rows: Iterable[ShotRow], quantity: str) -> tuple[list[float], int]:
    """The values of a quantity, and the count of the values left out because their image
    value is "estimated" (``IMAGE_STATUS``)."""
    status = IMAGE_STATUS.get(quantity)
    values: list[float] = []
    estimated = 0
    for r in rows:
        v = getattr(r, quantity)
        if v is None:
            continue
        if status is None or getattr(r, status) == "measured":
            values.append(v)
        elif getattr(r, status) == "estimated":
            estimated += 1
    return values, estimated


def summarise(sessions: Sequence[SessionRows]) -> list[SummaryRow]:
    """One row for each session and quantity, then the rows of all sessions (``all``)."""
    out = []
    for s in sessions:
        for q in QUANTITIES:
            values, estimated = _quantity(s.rows, q)
            out.append(summary_row(s.name, len(s.rows), s.with_result, q, values, estimated))
    rows = [r for s in sessions for r in s.rows]
    with_result = sum(s.with_result for s in sessions)
    for q in QUANTITIES:
        values, estimated = _quantity(rows, q)
        out.append(summary_row(ALL, len(rows), with_result, q, values, estimated))
    return out


# ---------------------------------------------------------------- CSV


def shots_csv(rows: Iterable[ShotRow]) -> str:
    return csv_text(SHOT_COLUMNS, (astuple(r) for r in rows))


def summary_csv(rows: Iterable[SummaryRow]) -> str:
    return csv_text(SUMMARY_COLUMNS, (astuple(r) for r in rows))


# ---------------------------------------------------------------- HTML

_CSS = """
.viz-root {
  color-scheme: light;
  --surface-1: #ffffff; --surface-2: #f5f5f5; --text-primary: #191919;
  --text-secondary: #666666; --grid: #e0e0e0; --series-1: #257de0; --series-2: #e07b25;
  --good: #0aac23; --serious: #f18a59; --critical: #dc3c3d;
}
@media (prefers-color-scheme: dark) {
  .viz-root {
    color-scheme: dark;
    --surface-1: #191919; --surface-2: #232323; --text-primary: #efefef;
    --text-secondary: #9c9c9c; --grid: #3a3a3a; --series-1: #338ced; --series-2: #f0913f;
  }
}
body { margin: 0; font: 14px/1.45 "Segoe UI", system-ui, sans-serif; }
.viz-root { background: var(--surface-1); color: var(--text-primary); padding: 24px 32px; }
h1 { font-size: 22px; margin: 0 0 4px; }
h2 { font-size: 18px; margin: 32px 0 4px; border-top: 1px solid var(--grid); padding-top: 16px; }
h3 { font-size: 14px; margin: 16px 0 4px; color: var(--text-secondary); font-weight: 600; }
.meta { color: var(--text-secondary); margin: 0 0 12px; }
.scroll { overflow-x: auto; }
table { border-collapse: collapse; margin: 8px 0; }
th, td { padding: 3px 10px; text-align: right; border-bottom: 1px solid var(--grid); }
th:first-child, td:first-child { text-align: left; }
td { white-space: nowrap; }
td.text { text-align: left; color: var(--text-secondary); white-space: normal; min-width: 16em; }
th.text { text-align: left; }
thead th { color: var(--text-secondary); font-weight: 600; }
.charts { display: flex; flex-wrap: wrap; gap: 8px 32px; }
.chart { margin: 0; }
svg text { fill: var(--text-primary); font: 12px "Segoe UI", system-ui, sans-serif; }
svg text.muted { fill: var(--text-secondary); }
svg .axis { stroke: var(--grid); stroke-width: 1; }
svg .equal { stroke: var(--text-secondary); stroke-width: 1; stroke-dasharray: 4 3; }
svg .club { fill: var(--series-1); stroke: var(--series-1); stroke-width: 1.5; }
svg .ball { fill: var(--series-2); stroke: var(--series-2); stroke-width: 1.5; }
svg .hollow { fill: var(--surface-1); }
.none, .empty { color: var(--text-secondary); font-style: italic; }
"""

_e = html.escape

#: The text of a cell without a value.
NO_VALUE = "no value"


def _none() -> str:
    return f'<span class="none">{NO_VALUE}</span>'


def _fixed(v: float | None, decimals: int, unit: str = "") -> str:
    if v is None:
        return _none()
    text = f"{v:.{decimals}f}"
    if text.startswith("-") and float(text) == 0.0:
        text = text[1:]
    return _e(text + unit)


def _pct(v: float | None) -> str:
    return _fixed(None if v is None else 100.0 * v, 2, " %")


def _speed(v: float | None, sigma: float | None, status: str) -> str:
    if v is None:
        return _none() if not status or status == "none" else _e(status)
    text = f"{v:.2f}" + ("" if sigma is None else f" ± {sigma:.2f}")
    return _e(text) + (f" <small>({_e(status)})</small>" if status and status != "measured" else "")


def _figure(title: str, body: str) -> str:
    return f'<figure class="chart"><h3>{_e(title)}</h3>{body}</figure>'


def _ticks(lo: float, hi: float, count: int = 5) -> list[float]:
    return [lo + (hi - lo) * k / (count - 1) for k in range(count)]


def equal_values_svg(
    title: str,
    points: Sequence[tuple[str, float, float, str]],
    x_label: str,
    y_label: str,
    digits: int = 1,
) -> str:
    """A chart with the same axis for x and y and the line of equal values. ``points``: (CSS
    class, x, y, tooltip), one or more. The report of the reference data uses it too."""
    left, right, top_pad, bottom = 56, 16, 12, 44
    plot = 300
    width, height = left + plot + right, top_pad + plot + bottom
    vals = [p[1] for p in points] + [p[2] for p in points]
    lo, hi = min(vals), max(vals)
    pad = max(0.05 * (hi - lo), 1.0)
    lo, hi = lo - pad, hi + pad

    def xp(v: float) -> float:
        return left + plot * (v - lo) / (hi - lo)

    def yp(v: float) -> float:
        return top_pad + plot - plot * (v - lo) / (hi - lo)

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" aria-label="{_e(title)}">'
    ]
    for t in _ticks(lo, hi):
        parts.append(
            f'<line class="axis" x1="{left}" y1="{yp(t):.1f}" x2="{left + plot}" '
            f'y2="{yp(t):.1f}"/><text class="muted" x="{left - 6}" y="{yp(t) + 4:.1f}" '
            f'text-anchor="end">{_fixed(t, digits)}</text>'
            f'<text class="muted" x="{xp(t):.1f}" y="{top_pad + plot + 16}" '
            f'text-anchor="middle">{_fixed(t, digits)}</text>'
        )
    parts.append(
        f'<line class="equal" x1="{xp(lo):.1f}" y1="{yp(lo):.1f}" x2="{xp(hi):.1f}" '
        f'y2="{yp(hi):.1f}"><title>equal values</title></line>'
    )
    for css, x, y, tip in points:
        parts.append(
            f'<circle class="{css}" cx="{xp(x):.1f}" cy="{yp(y):.1f}" r="4">'
            f"<title>{_e(tip)}</title></circle>"
        )
    parts.append(
        f'<text class="muted" x="{left + plot / 2:.1f}" y="{height - 6}" text-anchor="middle">'
        f"{_e(x_label)}</text>"
        f'<text class="muted" x="12" y="{top_pad + plot / 2:.1f}" text-anchor="middle" '
        f'transform="rotate(-90 12 {top_pad + plot / 2:.1f})">{_e(y_label)}</text>'
    )
    parts.append("</svg>")
    return "".join(parts)


def scatter_chart(rows: Sequence[ShotRow]) -> str:
    """Image speed (vertical) against radar speed (horizontal), the club and the ball, with
    the line of equal values. A hollow mark: the image value is not "measured"."""
    title = "Speed from the images against speed from the radar"
    points: list[tuple[str, ShotRow, float, float, str]] = []
    for r in rows:
        if r.club_speed_mps is not None and r.radar_club_speed_mps is not None:
            points.append(
                ("club", r, r.radar_club_speed_mps, r.club_speed_mps, r.club_speed_status)
            )
        if r.ball_speed_mps is not None and r.radar_ball_speed_mps is not None:
            points.append(
                ("ball", r, r.radar_ball_speed_mps, r.ball_speed_mps, r.ball_speed_status)
            )
    if not points:
        return _figure(
            title,
            '<p class="empty">No value to show: no shot record has a speed from the images and '
            "a speed from the radar for the same quantity (club or ball). The radar values of "
            "the shot records have the status none.</p>",
        )
    svg = equal_values_svg(
        title,
        [
            (
                f"{kind}{'' if status == 'measured' else ' hollow'}",
                radar,
                image,
                f"{r.session} record {r.record}, {kind}: images {image:.2f} m/s ({status}), "
                f"radar {radar:.2f} m/s",
            )
            for kind, r, radar, image, status in points
        ],
        "radar (m/s)",
        "images (m/s)",
    )
    legend = (
        '<p class="meta"><span style="color: var(--series-1)">&#9679;</span> club &nbsp; '
        '<span style="color: var(--series-2)">&#9679;</span> ball &nbsp; a hollow mark: the '
        "value from the images is not measured &nbsp; dashed line: equal values</p>"
    )
    return _figure(title, svg + legend)


def strip_chart(rows: Sequence[ShotRow]) -> str:
    """The values of ``mic_difference_us``: one mark for each shot record on one axis."""
    title = "Impact from the images minus impact from the microphone (mic_difference_us)"
    points = [(r, r.mic_difference_us) for r in rows if r.mic_difference_us is not None]
    if not points:
        return _figure(
            title,
            '<p class="empty">No value to show: no shot record has an impact time from the '
            "images and a microphone time.</p>",
        )
    left, right, plot, height = 16, 16, 440, 64
    width = left + plot + right
    span = max(abs(v) for _, v in points) * 1.1 or 1.0

    def xp(v: float) -> float:
        return left + plot * (v + span) / (2 * span)

    base = 24
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" aria-label="{_e(title)}">',
        f'<line class="axis" x1="{left}" y1="{base}" x2="{left + plot}" y2="{base}"/>',
        f'<line class="equal" x1="{xp(0):.1f}" y1="6" x2="{xp(0):.1f}" y2="{base + 12}"/>',
    ]
    for r, v in points:
        parts.append(
            f'<circle class="club" cx="{xp(v):.1f}" cy="{base}" r="4" fill-opacity="0.6">'
            f"<title>{_e(f'{r.session} record {r.record}: {v:.0f} us')}</title></circle>"
        )
    for t in (-span, 0.0, span):
        parts.append(
            f'<text class="muted" x="{xp(t):.1f}" y="{height - 10}" text-anchor="middle">'
            f"{t:.0f} us</text>"
        )
    parts.append("</svg>")
    return _figure(title, "".join(parts))


_SUMMARY_TITLES = {
    "radar_club_difference": "Club speed: (images - radar) / radar",
    "radar_ball_difference": "Ball speed: (images - radar) / radar",
    "mic_difference_us": "Impact: images - microphone (us)",
    "radar_lead_us": "Impact from the images - radar detection (us)",
}


def _summary_value(quantity: str, v: float | None) -> str:
    if quantity.endswith("_difference") and not quantity.startswith("mic"):
        return _pct(v)
    return _fixed(v, 0)


def _th(head: str) -> str:
    css = ' class="text"' if head in ("Quantity", "Note") else ""
    return f"<th{css}>{_e(head)}</th>"


def _summary_table(summary: Sequence[SummaryRow]) -> str:
    head = (
        "Session",
        "Quantity",
        "Shots",
        "With result",
        "n",
        "Estimated, left out",
        "Mean",
        "SD",
        "Median",
        "95 % of |value|",
        "Min",
        "Max",
    )
    rows = []
    for s in summary:
        stats = (s.mean, s.sd, s.median, s.p95_abs, s.min, s.max)
        cells = [
            f"<td>{_e(s.session)}</td>",
            f'<td class="text">{_e(_SUMMARY_TITLES[s.quantity])}</td>',
            f"<td>{s.shots}</td><td>{s.with_result}</td><td>{s.n}</td><td>{s.n_estimated}</td>",
        ]
        if s.n == 0:
            cells.append(f'<td colspan="6" class="text">{_none()}</td>')
        else:
            cells += [f"<td>{_summary_value(s.quantity, v)}</td>" for v in stats]
        rows.append("<tr>" + "".join(cells) + "</tr>")
    return (
        '<div class="scroll"><table><thead><tr>'
        + "".join(_th(h) for h in head)
        + "</tr></thead><tbody>"
        + "".join(rows)
        + "</tbody></table></div>"
    )


def _shot_table(rows: Sequence[ShotRow]) -> str:
    head = (
        "Session",
        "Record",
        "File",
        "Result",
        "Club, images (m/s)",
        "Club, radar (m/s)",
        "Club difference",
        "Ball, images (m/s)",
        "Ball, radar (m/s)",
        "Ball difference",
        "Images - microphone (us)",
        "Images - radar detection (us)",
        "Note",
    )
    body = []
    for r in rows:
        if not r.has_result:
            cells = [
                _e(r.session),
                str(r.record),
                _none(),
                _none(),
                *([_none()] * 6),
                _fixed(r.mic_difference_us, 0),
                _fixed(r.radar_lead_us, 0),
            ]
        else:
            cells = [
                _e(r.session),
                str(r.record),
                _e(r.analysis_file),
                _e(r.result),
                _speed(r.club_speed_mps, r.club_speed_sigma_mps, r.club_speed_status),
                _speed(r.radar_club_speed_mps, None, r.radar_club_speed_status),
                _pct(r.radar_club_difference),
                _speed(r.ball_speed_mps, None, r.ball_speed_status),
                _speed(r.radar_ball_speed_mps, None, r.radar_ball_speed_status),
                _pct(r.radar_ball_difference),
                _fixed(r.mic_difference_us, 0),
                _fixed(r.radar_lead_us, 0),
            ]
        body.append(
            "<tr>"
            + "".join(f"<td>{c}</td>" for c in cells)
            + f'<td class="text">{_e(r.note)}</td></tr>'
        )
    return (
        '<div class="scroll"><table><thead><tr>'
        + "".join(_th(h) for h in head)
        + "</tr></thead><tbody>"
        + "".join(body)
        + "</tbody></table></div>"
    )


def _count(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def _distance_sentence(rows: Iterable[ShotRow]) -> str:
    """The distances to the microphone that the rows use with their sound delays, or an empty
    text without a row."""
    used = [
        MicDistance(r.mic_distance_m, r.mic_distance_source)
        for r in rows
        if r.mic_distance_m is not None
    ]
    if not used:
        return ""
    delays = dict.fromkeys(
        f"{sound_delay_us(d.metres):.0f} us for {round(d.metres, 3):g} m" for d in used
    )
    return (
        f"Distance from the ball to the microphone: {distances_text(used)}. "
        f"Sound delay: {', '.join(delays)}. "
    )


def report_html(
    sessions: Sequence[SessionRows],
    summary: Sequence[SummaryRow],
    *,
    created_utc: str | None = None,
) -> str:
    """The HTML page: inline CSS and SVG, no script, no link to another file."""
    title = "FlopShot comparison of the images and the radar"
    rows = [r for s in sessions for r in s.rows]
    made = (created_utc or datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")).replace(
        ".000000Z", "Z"
    )
    with_result = sum(1 for r in rows if r.has_result)
    radar = sum(
        1 for r in rows if r.radar_club_speed_mps is not None or r.radar_ball_speed_mps is not None
    )
    notes = []
    if with_result < len(rows):
        notes.append(
            f"{_count(len(rows) - with_result, 'shot record')} without an analysis result that "
            "can be read: give the session to flopshot-analyse first."
        )
    if radar == 0:
        notes.append(
            "No shot record has a radar value. Thus the radar comparison has no value. (The "
            "simulated radar of the synthetic sessions gives no radar values.)"
        )
    synthetic = [s.name for s in sessions if s.synthetic]
    if synthetic:
        notes.append(
            f"{_count(len(synthetic), 'session')} of synthetic shots: these are not real shots."
        )
    sessions_text = "".join(
        f"<li>{_e(s.name)}{' (synthetic)' if s.synthetic else ''}: "
        f"{_count(len(s.rows), 'shot record')}, {s.with_result} with an analysis result, "
        f"{_count(s.missed, 'missed-shot record')} and {_count(s.partial, '.partial folder')} "
        "ignored</li>"
        for s in sessions
    )
    return (
        "<!DOCTYPE html>\n"
        '<html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{_e(title)}</title><style>{_CSS}</style></head>"
        f'<body><main class="viz-root"><h1>{_e(title)}</h1>'
        f'<p class="meta">Made {_e(made)} (UTC) by FlopShot {_e(__version__)}. '
        f"{_count(len(rows), 'shot record')} in {_count(len(sessions), 'session')}, "
        f"{with_result} with an analysis result, {radar} with a radar value. "
        f"{_e(_distance_sentence(rows))}"
        "The values come from the best analysis result of each record (shot record format, "
        "section 12.2).</p>"
        + "".join(f'<p class="empty">{_e(n)}</p>' for n in notes)
        + f"<ul>{sessions_text}</ul>"
        "<h2>Summary</h2>"
        '<p class="meta">A difference of the speeds is (images - radar) / radar, in percent. '
        "95 % of |value|: the 95th percentile of the absolute values. The statistics of a "
        'speed difference use only the rows with a "measured" value from the images; '
        '"Estimated, left out" gives the rows with an "estimated" value from the images.</p>'
        f"{_summary_table(summary)}"
        "<h2>Charts</h2>"
        f'<div class="charts">{scatter_chart(rows)}{strip_chart(rows)}</div>'
        "<h2>Shot records</h2>"
        f"{_shot_table(rows)}"
        "<h2>Files</h2>"
        f"<ul><li>{SHOTS_CSV}</li><li>{SUMMARY_CSV}</li><li>{REPORT_HTML}</li></ul>"
        "</main></body></html>\n"
    )


# ---------------------------------------------------------------- the files


def _write_atomic(path: Path, data: bytes) -> None:
    """Write a temporary file in the same folder, then replace ``path`` with it."""
    write_bytes_atomic(path, data, budget_s=5.0)


def write_report(
    sessions: Sequence[SessionRows],
    out: Path,
    *,
    created_utc: str | None = None,
) -> list[Path]:
    """Write the three files into ``out`` (made if necessary). Returns the paths."""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    summary = summarise(sessions)
    rows = [r for s in sessions for r in s.rows]
    files = {
        SHOTS_CSV: shots_csv(rows),
        SUMMARY_CSV: summary_csv(summary),
        REPORT_HTML: report_html(sessions, summary, created_utc=created_utc),
    }
    paths = []
    for name, text in files.items():
        path = out / name
        # The CSV files with a byte order mark, as dataset.stats.write_csv: Excel then reads the
        # characters of a session name correctly.
        _write_atomic(path, text.encode("utf-8-sig" if name.endswith(".csv") else "utf-8"))
        paths.append(path)
    return paths


def session_folder_of(path: Path) -> Path | None:
    """The session folder that contains ``path`` (or is ``path``), else None: the first folder
    from ``path`` up that has ``session.json``."""
    p = Path(path).resolve()
    for folder in (p, *p.parents):
        if (folder / names.SESSION_JSON).is_file():
            return folder
    return None


# ---------------------------------------------------------------- the command


class BadArgumentError(ValueError):
    """The report folder or the session folders cannot be used (the reason is in the text)."""


def checked_folders(sessions: Iterable[Path], out: Path) -> list[Path]:
    """The session folders, each one time. ``BadArgumentError`` if ``out`` is in a session folder,
    or if two different folders have the same name."""
    inside = session_folder_of(out)
    if inside is not None:
        raise BadArgumentError(
            f"--out {out} is in the session folder {inside.name}: give a report "
            "folder outside the sessions (the files of a session do not change)"
        )
    folders: list[Path] = []
    for folder in sessions:
        if any(folder.resolve() == f.resolve() for f in folders):
            continue
        if any(folder.name == f.name for f in folders):
            raise BadArgumentError(
                f"two session folders have the name {folder.name}: the rows cannot be told apart"
            )
        folders.append(folder)
    return folders


def _utc(text: str) -> str:
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"not an ISO 8601 time: {text}") from exc
    if dt.tzinfo is None:
        raise argparse.ArgumentTypeError("give the time with a time zone, for example ...Z")
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _distance(text: str) -> float:
    try:
        v = float(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"not a number: {text}") from exc
    if not math.isfinite(v) or v < 0.0:
        raise argparse.ArgumentTypeError(f"give a distance of 0 m or more, not {text}")
    return v


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog=PROG,
        description="Compare the values from the images with the radar values and the "
        "microphone time, for recorded and analysed sessions. It reads only files and writes "
        f"{SHOTS_CSV}, {SUMMARY_CSV} and {REPORT_HTML}. It writes nothing into a session.",
    )
    p.add_argument("sessions", nargs="+", type=Path, help="one or more session folders")
    p.add_argument(
        "--out",
        type=Path,
        default=DEFAULT_OUT,
        help=f"the report folder, not in a session folder (./{DEFAULT_OUT})",
    )
    p.add_argument(
        "--mic-distance-m",
        type=_distance,
        default=None,
        help="the distance from the ball to the microphone in metres, for the sound delay (that of "
        f"the session calibration of each record; without one {MIC_DISTANCE_M:g}, not measured)",
    )
    p.add_argument(
        "--utc",
        type=_utc,
        default=None,
        help="a fixed time for the report, ISO 8601, so that two runs give the same files "
        "(the computer time)",
    )
    return p


def _safe_output() -> None:
    """A character that the output cannot encode (a session name outside the code page, with
    the output redirected to a file) is written as an escape, not as an error."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            with contextlib.suppress(ValueError, OSError):
                reconfigure(errors="backslashreplace")


def main(argv: Sequence[str] | None = None) -> int:
    _safe_output()
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:  # argparse: a bad argument (2) or --help (0)
        return exc.code if isinstance(exc.code, int) else EXIT_BAD_ARGUMENT
    try:
        folders = checked_folders(args.sessions, args.out)
    except BadArgumentError as exc:
        print(f"{PROG}: {exc}", file=sys.stderr)
        return EXIT_BAD_ARGUMENT
    try:
        sessions = read_sessions(folders)
    except CompareError as exc:
        print(f"{PROG}: {exc}", file=sys.stderr)
        return EXIT_SESSION
    rows = [session_rows(s, mic_distance_m=args.mic_distance_m) for s in sessions]
    try:
        write_report(rows, args.out, created_utc=args.utc)
    except OSError as exc:
        print(f"{PROG}: the report cannot be written: {exc}", file=sys.stderr)
        return EXIT_NO_RESULT
    missing = 0
    for s in rows:
        print(
            f"Session {s.name}: {_count(len(s.rows), 'shot record')}, {s.with_result} with an "
            "analysis result.",
            flush=True,
        )
        for r in s.rows:
            if not r.has_result:
                missing += 1
                print(f"record {r.record:04d}: {r.note}", flush=True)
    print(f"Report: {args.out / REPORT_HTML}")
    return EXIT_NO_RESULT if missing else EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = [
    "ALL",
    "DEFAULT_OUT",
    "EXIT_BAD_ARGUMENT",
    "EXIT_NO_RESULT",
    "EXIT_OK",
    "EXIT_SESSION",
    "QUANTITIES",
    "REPORT_HTML",
    "SHOTS_CSV",
    "SHOT_COLUMNS",
    "SUMMARY_COLUMNS",
    "SUMMARY_CSV",
    "TIME_COLUMNS",
    "CompareError",
    "SessionRows",
    "ShotRow",
    "SummaryRow",
    "IMAGE_STATUS",
    "NOTE_MIC_FROM_ANALYSIS",
    "build_parser",
    "fmt",
    "fmt_time",
    "main",
    "read_sessions",
    "report_html",
    "session_folder_of",
    "session_rows",
    "shot_row",
    "shots_csv",
    "sound_delay_us",
    "summarise",
    "summary_csv",
    "write_report",
]
