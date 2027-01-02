"""The command ``flopshot-compare-reference``: FlopShot against the reference launch monitor (issue
#144; software/docs/dataset-export.md, section 10).

    flopshot-compare-reference SESSION [SESSION ...] [--out DIR] [--utc TEXT]

For each shot record with reference data, the report compares the six shot data keys of the best
analysis result with the values of ``reference.json``. It writes three CSV files and one HTML
page. The constant differences of each session (aim, level, speed factor) are in
``dataset.reference_offsets``.

What it reads (only files on the disk): ``session.json`` and the list of the records, and for each
record with reference data ``labels.json``, ``reference.json`` and the best analysis result (shot
record format, section 12.2; the full check of the fields, as ``flopshot-compare``). It calls no
analysis step and does not import the analysis package. It never writes into a session folder: the
default report folder is ``./reference-comparison``, and ``--out`` in a session folder is refused.

Rules:

- The difference is FlopShot minus reference, in the unit and with the sign of the key
  (``dataset.reference_view``). The sign rules of the device are not confirmed.
- Only a difference of two measured values counts in the statistics, and only for a record without
  a report (false trigger, bad capture). Each other row is in one of the columns ``n_reported``,
  ``n_estimated``, ``n_reference_calculated``, ``n_no_flopshot_value`` and
  ``n_no_reference_value``. Thus ``n`` and these five columns give ``records``.
- If ``labels.json`` of a record cannot be read, its club and its reports are not known: it is in
  the group ``(no club)`` and counts as a record without a report. The page and the output tell it.
- Real and synthetic sessions are never counted together.
- A statistic that is not a finite number is empty, and the page has a note.
- The CSV files have the rules of ``flopshot-compare`` (``dataset.csv_text``).

Exit status, the values of ``flopshot-compare``: 0; 1 when the files are written, but a shot record
with reference values has no analysis result that can be read (or when the files cannot be
written); 2 for a bad argument; 3 when a session folder cannot be read. A session without reference
data, and a reference.json or a labels.json that cannot be read, do not change the exit status (as
a shot.json that ``flopshot-compare`` cannot read): the report and the output tell it.
"""

from __future__ import annotations

import argparse
import math
import sys
from collections import Counter
from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import astuple, dataclass, field, fields
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np

from flopshot import __version__
from flopshot.dataset.analysis_index import FILE_UNITS, KEY_LABELS, key_title
from flopshot.dataset.comparison import (
    _CSS,
    ALL,
    EXIT_BAD_ARGUMENT,
    EXIT_NO_RESULT,
    EXIT_OK,
    EXIT_SESSION,
    BadArgumentError,
    CompareError,
    _best,
    _count,
    _e,
    _figure,
    _fixed,
    _none,
    _safe_output,
    _utc,
    _write_atomic,
    checked_folders,
    equal_values_svg,
    read_sessions,
    summary_row,
)
from flopshot.dataset.csv_text import csv_text
from flopshot.dataset.reference_entry import value_text
from flopshot.dataset.reference_index import RecordReference, read_record_reference
from flopshot.dataset.reference_offsets import (
    CUT,
    MIN_SHOTS,
    OFFSET_COLUMNS,
    OPPOSITE_TEXT,
    OffsetRow,
    line,
    offsets,
    quantity_title,
    session_offsets,
    value_texts,
)
from flopshot.dataset.reference_view import (
    COUNTS,
    ESTIMATED,
    NO_FLOPSHOT_VALUE,
    NO_REFERENCE_VALUE,
    REASON_TEXTS,
    REFERENCE_CALCULATED,
    REFERENCE_FIELDS,
    REPORTED,
    SPEED_KEYS,
    Pair,
    _signed,
    pair,
)
from flopshot.dataset.shotdata import (
    KEY_NAMES,
    MPS_PER_MPH,
    ShotData,
    no_shot_data,
    shot_data_from_result,
)
from flopshot.storage import names
from flopshot.storage import reference as ref
from flopshot.storage.reader import FormatError, RecordRef, SessionData, read_labels
from flopshot.storage.reference import FIELDS, FLOPSHOT_KEYS, NO_DATA, SIGN_RULES, State

PROG = "flopshot-compare-reference"
DEFAULT_OUT = Path("reference-comparison")
SHOTS_CSV = "reference_shots.csv"
SUMMARY_CSV = "reference_summary.csv"
OFFSETS_CSV = "reference_offsets.csv"
REPORT_HTML = "reference_report.html"

NO_CLUB = "(no club)"
LEVEL_FLAG = "level_not_confirmed"
LEVEL_CONFIRMED = "spirit_level_adjusted"
#: The keys that the flag ``level_not_confirmed`` applies to (shot record format, section 12.6).
LEVEL_KEYS = ("vla_deg", "hla_deg", "spin_axis_deg")

GROUPS = ("session", "club", "session_club", "all")
"""The values of the column ``group`` of ``reference_summary.csv``, in the sequence of the file."""


# ---------------------------------------------------------------- one record


@dataclass(frozen=True, slots=True)
class ReferenceShot:
    """One record with reference data, or with a reference.json that has a problem. ``pairs``: one
    for each shot data key. ``reading``: empty if the file cannot be read.
    ``level_not_confirmed``: None without an analysis result. ``labels_read``: False if labels.json
    cannot be read; the club and the reports are then not known."""

    session: str
    synthetic: bool
    record: int
    kind: str
    club: str | None = None
    ball: str | None = None
    false_trigger: bool | None = None
    bad_capture: bool | None = None
    reading: str = ref.NONE
    state: State = NO_DATA
    analysis_file: str = ""
    analysis_version: str = ""
    result: str = ""
    level_reference: str = ""
    level_not_confirmed: bool | None = None
    pairs: tuple[Pair, ...] = ()
    note: str = ""
    labels_read: bool = True
    #: The ball values are those of the flight after a bounce on the mat (not in the shots file).
    bounced: bool = False

    @property
    def in_statistics(self) -> bool:
        """A shot record with reference values: its pairs are the rows of the statistics. The
        reason of each pair tells if it counts."""
        return self.kind == names.SHOT and self.reading == ref.VALUES

    @property
    def has_data(self) -> bool:
        return self.reading in (ref.VALUES, ref.NO_READING)

    @property
    def no_result(self) -> bool:
        """A shot record with reference values and without a result that can be read."""
        return self.in_statistics and not self.analysis_file

    @property
    def reports_text(self) -> str:
        """The reports of the user: ``false trigger, bad capture``. Empty without a report."""
        if not self.labels_read:
            return "not known"
        found = (("false trigger", self.false_trigger), ("bad capture", self.bad_capture))
        return ", ".join(text for text, on in found if on)

    @property
    def club_name(self) -> str:
        return self.club or NO_CLUB


SHOT_COLUMNS = (
    "session",
    "synthetic",
    "record",
    "kind",
    "club",
    "ball",
    "false_trigger",
    "bad_capture",
    "reading",
    "source",
    "entry_utc",
    "device_model",
    "device_serial",
    "device_ball",
    "analysis_file",
    "analysis_version",
    "result",
    "level_reference",
    "level_not_confirmed",
    *(
        column
        for key in KEY_NAMES
        for column in (
            key,
            f"{key}_status",
            f"reference_{key}",
            f"reference_{key}_kind",
            f"{key}_difference",
            f"{key}_use",
        )
    ),
    "note",
)
"""The columns of ``reference_shots.csv``, in their sequence."""


def _shot_cells(s: ReferenceShot) -> list[Any]:
    state = s.state
    out: list[Any] = [s.session, s.synthetic, s.record, s.kind, s.club, s.ball]
    out += [s.false_trigger, s.bad_capture, s.reading, state.source, state.entry_utc]
    out += [state.device.model, state.device.serial, state.ball]
    out += [s.analysis_file, s.analysis_version, s.result, s.level_reference]
    out.append(s.level_not_confirmed)
    for p in s.pairs:
        use = p.reason if s.in_statistics else ""
        out += [p.flopshot, p.status, p.reference, p.kind, p.difference, use]
    return [*out, s.note]


def reference_shot(
    session: str, synthetic: bool, record: RecordRef, found: RecordReference
) -> ReferenceShot:
    """The row of one record. ``found``: its reference data."""
    notes = list(found.notes)
    values: dict[str, Any] = {}
    try:
        labels = read_labels(record.path)
        values = {
            "labels_read": True,
            "club": labels.club,
            "ball": labels.ball,
            "false_trigger": labels.false_trigger,
            "bad_capture": labels.bad_capture,
        }
    except (OSError, FormatError, ValueError) as exc:  # the text can have the path
        notes.append(f"{names.LABELS_JSON} cannot be read ({type(exc).__name__})")
        values = {"labels_read": False}
    reported = bool(values.get("false_trigger") or values.get("bad_capture"))
    data: ShotData = no_shot_data()
    if record.kind == names.SHOT:
        chosen, more = _best(record.path)
        notes += more
        if chosen is not None:
            content = chosen.data or {}
            data = shot_data_from_result(content, chosen.path.name)
            values.update(
                analysis_file=chosen.path.name,
                analysis_version=data.analysis_version or "",
                result=data.result or "",
                level_reference=content.get("level_reference") or "",
                level_not_confirmed=LEVEL_FLAG in data.flags,
                bounced=data.bounced,
            )
    return ReferenceShot(
        session,
        synthetic,
        record.number,
        record.kind,
        **values,
        reading="" if found.error is not None else found.reading,
        state=found.state if found.has_data else NO_DATA,
        pairs=tuple(pair(key, data, found.state, reported=reported) for key in KEY_NAMES),
        note="; ".join(notes),
    )


# ---------------------------------------------------------------- sessions


@dataclass(slots=True)
class ReferenceSession:
    """The rows and the counts of one session. ``shots``, ``missed``: all the records of the kind.
    ``problems``: the records whose reference.json has a problem or cannot be read. ``device``,
    ``position``: texts of ``settings.reference``."""

    name: str
    synthetic: bool
    shots: int = 0
    missed: int = 0
    partial: int = 0
    problems: int = 0
    rows: list[ReferenceShot] = field(default_factory=list)
    device: str = ""
    ball: str = ""
    position: str = ""
    notes: tuple[str, ...] = ()

    def count(self, test: Callable[[ReferenceShot], bool]) -> int:
        return sum(1 for r in self.rows if test(r))

    @property
    def with_values(self) -> int:
        """The shot records with reference values: the rows of the statistics."""
        return self.count(lambda r: r.in_statistics)

    @property
    def no_reading(self) -> int:
        """The shot records with the mark "no reading"."""
        return self.count(lambda r: r.kind == names.SHOT and r.reading == ref.NO_READING)

    @property
    def without(self) -> int:
        """The shot records without reference data (also if the file cannot be read)."""
        return self.shots - self.with_values - self.no_reading

    @property
    def missed_with_values(self) -> int:
        """The device read a shot that FlopShot missed."""
        return self.count(lambda r: r.kind == names.MISSED and r.reading == ref.VALUES)

    @property
    def false_with_values(self) -> int:
        return self.count(lambda r: r.in_statistics and r.false_trigger is True)

    @property
    def bad_with_values(self) -> int:
        return self.count(lambda r: r.in_statistics and r.bad_capture is True)

    @property
    def level_text(self) -> str:
        """The level of the shot records with reference values that have a result."""
        found: Counter[str] = Counter()
        for r in self.rows:
            if not r.in_statistics or r.no_result:
                continue
            if r.level_not_confirmed:
                found[f"not confirmed ({r.level_reference or 'not known'})"] += 1
            elif r.level_reference == LEVEL_CONFIRMED:
                found["spirit level adjusted"] += 1
            else:
                found["not known (no session calibration)"] += 1
        return ", ".join(f"{text}: {_count(n, 'shot')}" for text, n in sorted(found.items()))


def _settings_texts(data: SessionData) -> tuple[str, str, str, tuple[str, ...]]:
    """The device, the ball type, the position and the problems of ``settings.reference``."""
    stored = data.info.extra.get("settings")
    settings, problems = ref.read_reference_settings(data.info)
    if not isinstance(stored, dict) or stored.get(ref.REFERENCE_SETTINGS_KEY) is None:
        return "", "", "", tuple(problems)
    d = settings.device
    parts = [d.model or "model not known"]
    for title, text in (
        ("serial", d.serial),
        ("app", d.app_version),
        ("firmware", d.firmware_version),
    ):
        if text:
            parts.append(f"{title} {text}")
    position = []
    if settings.behind_ball_m is not None:
        position.append(f"{settings.behind_ball_m:g} m behind the ball")
    if settings.offset_right_m is not None:
        side = "right" if settings.offset_right_m >= 0 else "left"
        position.append(f"{abs(settings.offset_right_m):g} m to the {side} of the target line")
    return ", ".join(parts), settings.ball or "", ", ".join(position), tuple(problems)


def session_shots(data: SessionData) -> ReferenceSession:
    """The records of one session with reference data, in the sequence of the record number."""
    device, ball, position, problems = _settings_texts(data)
    out = ReferenceSession(
        data.folder.name,
        data.info.synthetic is not None,
        partial=len(data.partial),
        device=device,
        ball=ball,
        position=position,
        notes=problems,
    )
    for record in sorted(data.records, key=lambda r: r.number):
        if record.kind == names.SHOT:
            out.shots += 1
        else:
            out.missed += 1
        found = read_record_reference(record.path)
        if found.notes:
            out.problems += 1
        if found.has_data or found.notes:
            out.rows.append(reference_shot(out.name, out.synthetic, record, found))
    return out


# ---------------------------------------------------------------- summary


@dataclass(frozen=True, slots=True)
class SummaryRow:
    """One row of ``reference_summary.csv``. The fields are the columns. ``records``: the shot
    records of the group with reference values. ``n``: the differences in the statistics.
    ``n_level_not_confirmed``: those of ``n`` whose result has the flag (``LEVEL_KEYS``)."""

    group: str
    session: str
    club: str
    synthetic: bool
    quantity: str
    records: int
    n: int = 0
    n_reported: int = 0
    n_estimated: int = 0
    n_reference_calculated: int = 0
    n_no_flopshot_value: int = 0
    n_no_reference_value: int = 0
    n_level_not_confirmed: int = 0
    mean: float | None = None
    #: The sample standard deviation (n - 1). None for fewer than 2 values.
    sd: float | None = None
    median: float | None = None
    mean_abs: float | None = None
    min: float | None = None
    max: float | None = None

    @property
    def not_finite(self) -> bool:
        """A statistic of the row is not a finite number: its field is None."""
        stats = (self.mean, self.median, self.mean_abs, self.min, self.max)
        return self.n > 0 and (None in stats or (self.n > 1 and self.sd is None))


SUMMARY_COLUMNS = tuple(f.name for f in fields(SummaryRow))


def _finite(value: float | None) -> float | None:
    return value if value is not None and math.isfinite(value) else None


def _summary(
    group: str, session: str, club: str, synthetic: bool, shots: Sequence[ReferenceShot]
) -> list[SummaryRow]:
    out = []
    for i, key in enumerate(KEY_NAMES):
        reasons = Counter(s.pairs[i].reason for s in shots)
        counted = [s for s in shots if s.pairs[i].reason == COUNTS]
        values = [d for s in counted if (d := s.pairs[i].difference) is not None]
        level = sum(1 for s in counted if s.level_not_confirmed) if key in LEVEL_KEYS else 0
        with np.errstate(all="ignore"):  # an overflow gives a number that is not finite
            stats = summary_row(session, len(shots), len(shots), key, values)
        mean_abs = sum(abs(v) for v in values) / len(values) if values else None
        out.append(
            SummaryRow(
                group,
                session,
                club,
                synthetic,
                key,
                len(shots),
                stats.n,
                reasons[REPORTED],
                reasons[ESTIMATED],
                reasons[REFERENCE_CALCULATED],
                reasons[NO_FLOPSHOT_VALUE],
                reasons[NO_REFERENCE_VALUE],
                level,
                *(
                    _finite(v)
                    for v in (stats.mean, stats.sd, stats.median, mean_abs, stats.min, stats.max)
                ),
            )
        )
    return out


def summarise(sessions: Sequence[ReferenceSession]) -> list[SummaryRow]:
    """The rows of each group and quantity: first the real sessions, then the synthetic ones. A
    session without reference values has rows with ``records`` 0."""
    out: list[SummaryRow] = []
    for synthetic in (False, True):
        part = [s for s in sessions if s.synthetic == synthetic]
        if not part:
            continue
        shots = {s.name: [r for r in s.rows if r.in_statistics] for s in part}
        every = [r for rows in shots.values() for r in rows]
        for name, rows in shots.items():
            out += _summary("session", name, ALL, synthetic, rows)
        for club in _clubs(every):
            rows = [r for r in every if r.club_name == club]
            out += _summary("club", ALL, club, synthetic, rows)
        for name, own in shots.items():
            for club in _clubs(own):
                rows = [r for r in own if r.club_name == club]
                out += _summary("session_club", name, club, synthetic, rows)
        out += _summary("all", ALL, ALL, synthetic, every)
    return out


def _clubs(shots: Iterable[ReferenceShot]) -> list[str]:
    """The clubs in the order of the text, then ``NO_CLUB``."""
    return sorted({s.club_name for s in shots}, key=lambda c: (c == NO_CLUB, c))


def shots_csv(shots: Iterable[ReferenceShot]) -> str:
    return csv_text(SHOT_COLUMNS, (_shot_cells(s) for s in shots))


def summary_csv(rows: Iterable[SummaryRow]) -> str:
    return csv_text(SUMMARY_COLUMNS, (astuple(r) for r in rows))


def offsets_csv(rows: Iterable[OffsetRow]) -> str:
    return csv_text(OFFSET_COLUMNS, (astuple(r) for r in rows))


# ---------------------------------------------------------------- HTML

_MORE_CSS = """
svg .reported { stroke: var(--serious); stroke-dasharray: 2 2; }
svg .bias { stroke: var(--series-2); stroke-width: 3; }
.limits { border-left: 4px solid var(--serious); padding: 4px 16px; background: var(--surface-2); }
"""

_LEGEND = (
    '<p class="meta"><span style="color: var(--series-1)">&#9679;</span> a shot whose difference '
    "counts &nbsp; a hollow mark: the difference does not count, because one of the two values is "
    "not measured &nbsp; a hollow mark with an orange broken line: the record has a report (false "
    'trigger or bad capture) and does not count &nbsp; <span style="color: var(--series-2)">|'
    "</span> the mean (bias) of the club &nbsp; dashed line: equal values</p>"
)
_NO_PAIR = (
    '<p class="empty">No value to show: no shot record has a FlopShot value and a reference value '
    "for this quantity.</p>"
)


def _table(head: Sequence[str], rows: Iterable[Sequence[str]], text: Sequence[str] = ()) -> str:
    """``rows``: cells in HTML. ``text``: the columns with text (aligned left)."""

    def css(title: str) -> str:
        return ' class="text"' if title in text else ""

    body = "".join(
        "<tr>" + "".join(f"<td{css(t)}>{c}</td>" for t, c in zip(head, row, strict=True)) + "</tr>"
        for row in rows
    )
    return (
        '<div class="scroll"><table><thead><tr>'
        + "".join(f"<th{css(t)}>{_e(t)}</th>" for t in head)
        + f"</tr></thead><tbody>{body}</tbody></table></div>"
    )


def _value(key: str, value: float | None, *, signed: bool = False) -> str:
    """A value in the unit of the key; a speed also in mph."""
    if value is None:
        return _none()
    unit, digits = FILE_UNITS[key]
    sign = "+" if signed and round(value, digits) > 0 else ""
    text = f"{sign}{_fixed(value, digits)} {unit}"
    if key in SPEED_KEYS:
        text += f" ({sign}{_fixed(value / MPS_PER_MPH, 1)} mph)"
    return text


def _tip(s: ReferenceShot, p: Pair) -> str:
    assert p.flopshot is not None and p.reference is not None and p.difference is not None
    unit, digits = FILE_UNITS[p.key]
    use = "" if p.reason == COUNTS else f"; {REASON_TEXTS[p.reason]}"
    return (
        f"{s.session} record {s.record}, {s.club_name}: FlopShot {_fixed(p.flopshot, digits)} "
        f"{unit} ({p.status}), reference {_fixed(p.reference, digits)} {unit} ({p.kind}), "
        f"difference {_signed(p.difference, digits)} {unit}{use}"
    )


#: A chart does not show a point with a larger number: the scale would not be a finite number.
_CHART_LIMIT = 1e300


def _in_chart(p: Pair) -> bool:
    return all(abs(v or 0.0) <= _CHART_LIMIT for v in (p.flopshot, p.reference, p.difference))


def _points(shots: Iterable[ReferenceShot], key: str) -> list[tuple[ReferenceShot, Pair]]:
    i = KEY_NAMES.index(key)
    pairs = ((s, s.pairs[i]) for s in shots)
    return [(s, p) for s, p in pairs if p.difference is not None and _in_chart(p)]


def _mark(p: Pair) -> str:
    if p.reason == REPORTED:
        return "club hollow reported"
    return "club" if p.reason == COUNTS else "club hollow"


def value_chart(shots: Sequence[ReferenceShot], key: str) -> str:
    """FlopShot (vertical) against the reference (horizontal), with the line of equal values."""
    title = f"{KEY_LABELS[key]}: FlopShot against the reference"
    points = _points(shots, key)
    if not points:
        return _figure(title, _NO_PAIR)
    unit, digits = FILE_UNITS[key]
    svg = equal_values_svg(
        title,
        [(_mark(p), p.reference or 0.0, p.flopshot or 0.0, _tip(s, p)) for s, p in points],
        f"reference ({unit})",
        f"FlopShot ({unit})",
        min(digits, 1),
    )
    return _figure(title, svg)


def club_chart(shots: Sequence[ReferenceShot], key: str) -> str:
    """The differences on one axis for each club, with the mean of the differences that count."""
    title = f"{KEY_LABELS[key]}: FlopShot minus reference by club"
    points = _points(shots, key)
    if not points:
        return _figure(title, _NO_PAIR)
    unit, digits = FILE_UNITS[key]
    clubs = _clubs(s for s, _ in points)
    left, right, plot, row_h, top = 96, 40, 340, 26, 8
    width, bottom = left + plot + right, top + row_h * len(clubs)
    height = bottom + 24
    span = max(abs(p.difference or 0.0) for _, p in points) * 1.1 or 1.0

    def xp(v: float) -> float:
        return left + plot * (v + span) / (2 * span)

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" aria-label="{_e(title)}">',
        f'<line class="equal" x1="{xp(0):.1f}" y1="{top}" x2="{xp(0):.1f}" y2="{bottom}">'
        "<title>no difference</title></line>",
    ]
    for row, club in enumerate(clubs):
        y = top + row_h * row + row_h / 2
        own = [(s, p) for s, p in points if s.club_name == club]
        shown = club if len(club) <= 12 else f"{club[:11]}…"
        parts.append(
            f'<g><title>{_e(club)}</title><text x="{left - 8}" y="{y + 4:.1f}" '
            f'text-anchor="end">{_e(shown)}</text></g>'
            f'<line class="axis" x1="{left}" y1="{y:.1f}" x2="{left + plot}" y2="{y:.1f}"/>'
        )
        for s, p in own:
            parts.append(
                f'<circle class="{_mark(p)}" cx="{xp(p.difference or 0.0):.1f}" cy="{y:.1f}" '
                f'r="4"><title>{_e(_tip(s, p))}</title></circle>'
            )
        counted = [p.difference or 0.0 for _, p in own if p.reason == COUNTS]
        if counted:
            mean = sum(counted) / len(counted)
            text = f"{club}: mean {_signed(mean, digits)} {unit}, n = {len(counted)}"
            parts.append(
                f'<line class="bias" x1="{xp(mean):.1f}" y1="{y - 9:.1f}" x2="{xp(mean):.1f}" '
                f'y2="{y + 9:.1f}"><title>{_e(text)}</title></line>'
            )
    for t in (-span, 0.0, span):
        parts.append(
            f'<text class="muted" x="{xp(t):.1f}" y="{height - 6}" text-anchor="middle">'
            f"{_fixed(t, min(digits, 1))} {unit}</text>"
        )
    parts.append("</svg>")
    return _figure(title, "".join(parts))


#: The sequence of the tables of the page.
_TABLES = ("all", "session", "club", "session_club")
_GROUP_TITLES = {
    "session": "By session",
    "club": "By club",
    "session_club": "By session and club",
    "all": "All sessions and clubs",
}


#: The note of an angle in a table whose groups can contain more than one session.
_SESSIONS_NOTE = (
    "<br><small>More than one session: the spread contains<br>"
    "the differences between the angles of the sessions.</small>"
)


def _summary_table(group: str, rows: Sequence[SummaryRow], joined: Collection[str]) -> str:
    """``joined``: the clubs (and ``ALL``) with shots of more than one session."""
    own = {
        "session": ("Session",),
        "club": ("Club",),
        "session_club": ("Session", "Club"),
        "all": (),
    }[group]
    head = (
        *own,
        "Quantity",
        "Shots",
        "n",
        "With a report",
        "FlopShot estimated",
        "Reference calculated",
        "No FlopShot value",
        "No reference value",
        "Level not confirmed",
        "Mean (bias)",
        "SD (spread)",
        "Median",
        "Mean of |difference|",
        "Min",
        "Max",
    )
    body = []
    for s in rows:
        cells = [_e(s.session if name == "Session" else s.club) for name in own]
        angles = group in ("club", "all") and s.club in joined and s.quantity in LEVEL_KEYS
        cells.append(_e(key_title(s.quantity)) + (_SESSIONS_NOTE if angles else ""))
        cells += [
            str(v)
            for v in (
                s.records,
                s.n,
                s.n_reported,
                s.n_estimated,
                s.n_reference_calculated,
                s.n_no_flopshot_value,
                s.n_no_reference_value,
                s.n_level_not_confirmed if s.quantity in LEVEL_KEYS else "-",
            )
        ]
        cells += [
            _value(s.quantity, s.mean, signed=True),
            _value(s.quantity, s.sd),
            _value(s.quantity, s.median, signed=True),
            _value(s.quantity, s.mean_abs),
            _value(s.quantity, s.min, signed=True),
            _value(s.quantity, s.max, signed=True),
        ]
        body.append(cells)
    return f"<h3>{_GROUP_TITLES[group]}</h3>{_table(head, body)}"


def _part(
    title: str, note: str, sessions: Sequence[ReferenceSession], summary: Sequence[SummaryRow]
) -> str:
    """The summary and the charts of the real sessions or of the synthetic sessions."""
    if not sessions:
        return ""
    shots = [r for s in sessions for r in s.rows if r.in_statistics]
    head = f'<h2>{_e(title)}</h2><p class="meta">{_e(note)}</p>'
    if not shots:
        return head + '<p class="empty">No shot record has reference values.</p>'
    found = {(club, r.session) for r in shots for club in (r.club_name, ALL)}
    joined = {club for club, n in Counter(club for club, _ in found).items() if n > 1}
    tables = "".join(
        _summary_table(g, [r for r in summary if r.group == g], joined) for g in _TABLES
    )
    charts = "".join(
        f'<div class="charts">{value_chart(shots, k)}{club_chart(shots, k)}</div>'
        for k in KEY_NAMES
    )
    return f"{head}{tables}{_LEGEND}{charts}"


def _rule_text(key: str) -> str:
    rule = SIGN_RULES[key]
    if rule.absolute:
        text = "a number: without its sign"
    else:
        text = f"a number: the {'same' if rule.factor > 0 else 'opposite'} sign"
    if rule.right is not None:
        text += "; R positive, L negative" if rule.right > 0 else "; L positive, R negative"
    return text


def _limits(sessions: Sequence[ReferenceSession]) -> str:
    rules = _table(
        ("Value of the device", "Value of FlopShot", "Rule", "On the device", "Source"),
        (
            (
                _e(FIELDS[key].title),
                _e(FLOPSHOT_KEYS[key]),
                _e(_rule_text(key)),
                "confirmed" if rule.confirmed else "not confirmed",
                _e(rule.source),
            )
            for key, rule in SIGN_RULES.items()
        ),
        ("Value of FlopShot", "Rule", "On the device", "Source"),
    )
    flagged = sum(
        s.count(lambda r: r.in_statistics and bool(r.level_not_confirmed)) for s in sessions
    )
    level = (
        f"{_count(flagged, 'shot record')} of this report {'has' if flagged == 1 else 'have'} the "
        f"flag {LEVEL_FLAG}."
        if flagged
        else f"No shot record of this report has the flag {LEVEL_FLAG}."
    )
    return (
        '<h2>Limits</h2><div class="limits"><ul>'
        "<li>The reference values are not true values. The reference device has its own errors. A "
        "difference does not tell which of the two values is wrong.</li>"
        "<li>The sign rules of the reference device below are published data or assumptions. A "
        "rule with the mark &quot;not confirmed&quot; was not examined on the device. A wrong rule "
        "gives a wrong difference for each shot.</li>"
        "<li>Horizontal launch angle: the difference contains the angle between the aim line of "
        "the device and the target line of the session calibration. This angle is a constant of "
        "the session. Thus the bias is not an error of FlopShot alone: look at the spread of each "
        "session. A group with more than one session also contains the differences between the "
        "angles of these sessions.</li>"
        "<li>Launch angles and spin axis: if the level of a session is not confirmed, these values "
        f"of FlopShot are relative to the mat, not to the horizontal plane. {_e(level)}</li>"
        "<li>The definition of the spin rate and of the spin axis of the reference device was not "
        "found. The report assumes the definition of FlopShot.</li>"
        f"</ul>{rules}</div>"
    )


def _sessions_part(sessions: Sequence[ReferenceSession]) -> str:
    unknown = '<span class="none">not known</span>'

    def text(value: str) -> str:
        return _e(value) if value else unknown

    names_of = [_e(f"{s.name} (synthetic)" if s.synthetic else s.name) for s in sessions]
    devices = _table(
        ("Session", "Reference device", "Ball type for the device", "Position", "Level", "Note"),
        (
            (
                name,
                text(s.device),
                text(s.ball),
                text(s.position),
                text(s.level_text),
                _e("; ".join(s.notes)),
            )
            for name, s in zip(names_of, sessions, strict=True)
        ),
        ("Reference device", "Ball type for the device", "Position", "Level", "Note"),
    )
    counts = _table(
        (
            "Session",
            "Shot records",
            "With reference values",
            "No reading",
            "Without reference data",
            "False triggers with reference values",
            "Bad captures with reference values",
            "Missed-shot records",
            "Missed shots with reference values",
            "Reference files with a problem",
            ".partial folders (ignored)",
        ),
        (
            (
                name,
                *(
                    str(n)
                    for n in (
                        s.shots,
                        s.with_values,
                        s.no_reading,
                        s.without,
                        s.false_with_values,
                        s.bad_with_values,
                        s.missed,
                        s.missed_with_values,
                        s.problems,
                        s.partial,
                    )
                ),
            )
            for name, s in zip(names_of, sessions, strict=True)
        ),
    )
    return (
        f"<h2>Sessions</h2>{devices}{counts}"
        '<p class="meta">Device, ball type and position: the settings of the session. The columns '
        "from &quot;With reference values&quot; to &quot;Without reference data&quot; count the "
        "shot records. A false trigger or a bad capture (reports of the user) does not count in "
        "the statistics; a record can have the two reports. A missed shot with reference values: "
        "the device read a shot that FlopShot missed.</p>"
    )


def _offsets_part(rows: Sequence[OffsetRow]) -> str:
    """The constant differences of each session (``dataset.reference_offsets``)."""
    head = (
        "Session",
        "Quantity",
        "FlopShot against reference",
        "Uncertainty (1 sigma)",
        "Limits of 95 %",
        "Scatter of one shot",
        "Shots that count",
        "of these estimated",
        "Left out (records)",
        "Result",
    )
    body = []
    for r in rows:
        if r.value is None:
            result = f"no result: fewer than {MIN_SHOTS} shots that agree"
        else:
            result = "a difference" if r.differs else "no difference found"
        if r.opposite:
            result = OPPOSITE_TEXT
        body.append(
            (
                _e(f"{r.session} (synthetic)" if r.synthetic else r.session),
                _e(quantity_title(r.quantity)),
                *(_e(text) or _none() for text in value_texts(r)),
                f"{r.used} of {r.shots}",
                str(r.estimated),
                _e(r.wrong_records.replace(" ", ", ")),
                _e(result),
            )
        )
    return (
        "<h2>Constant differences of each session</h2>"
        '<p class="meta">One number for all the shots of a session: FlopShot minus reference for '
        "the angles, FlopShot divided by reference for the ball speed. <strong>The reference "
        "device is not a true value:</strong> a difference can be an error of each of the two "
        "devices. The aim contains the angle between the aim line of the device and the target "
        "line of the session calibration, and the level contains the slope of the mat if the "
        "level is not confirmed. The report changes no value of FlopShot. Estimated FlopShot "
        "values also count here. A shot with a report, a shot after a bounce and a calculated "
        f"reference value do not count. A shot that is more than {CUT:g} times the robust scatter "
        "from the median is left out.</p>"
        + _table(head, body, ("Quantity", "Left out (records)", "Result"))
    )


def _shot_table(shots: Sequence[ReferenceShot]) -> str:
    keys = (KEY_LABELS[k] for k in KEY_NAMES)
    head = ("Session", "Record", "Club", "Report", "Analysis", *keys, "Note")

    def cell(s: ReferenceShot, p: Pair) -> str:
        shown = s.state.values.get(REFERENCE_FIELDS[p.key])
        device = "" if shown is None else f", device: {_e(value_text(shown, with_unit=True))}"
        status = "" if p.flopshot is None else f" ({_e(p.status)})"
        kind = "" if p.kind is None else f" ({_e(p.kind)})"
        left_out = s.in_statistics and p.reason in (REPORTED, ESTIMATED, REFERENCE_CALCULATED)
        use = f"<br><small>{_e(REASON_TEXTS[p.reason])}</small>" if left_out else ""
        return (
            f"FlopShot: {_value(p.key, p.flopshot)}{status}<br>"
            f"Reference: {_value(p.key, p.reference)}{kind}{device}<br>"
            f"Difference: {_value(p.key, p.difference, signed=True)}{use}"
        )

    body = []
    for s in shots:
        what = "missed shot" if s.kind == names.MISSED else s.analysis_file or ""
        if s.reading == ref.VALUES:
            cells = [cell(s, p) for p in s.pairs]
        else:
            word = "no reading" if s.reading == ref.NO_READING else "no reference data"
            cells = [_e(word)] * len(KEY_NAMES)
        session = f"{s.session} (synthetic)" if s.synthetic else s.session
        body.append(
            (
                _e(session),
                str(s.record),
                _e(s.club_name),
                _e(s.reports_text),
                _e(what) or _none(),
                *cells,
                _e(s.note),
            )
        )
    return _table(head, body, ("Note",))


def _labels_notes(sessions: Sequence[ReferenceSession]) -> list[str]:
    """The records whose labels.json cannot be read."""
    found = {s.name: [r.record for r in s.rows if not r.labels_read] for s in sessions}
    count = sum(len(numbers) for numbers in found.values())
    if not count:
        return []
    where = "; ".join(
        f"{name} record {', '.join(f'{n:04d}' for n in numbers)}"
        for name, numbers in found.items()
        if numbers
    )
    return [
        f"{_count(count, 'record')} with a {names.LABELS_JSON} that cannot be read ({where}): the "
        f"club and the reports are not known. Such a record is in the group {NO_CLUB} and counts "
        "as a record without a report."
    ]


def _number_notes(sessions: Sequence[ReferenceSession], summary: Sequence[SummaryRow]) -> list[str]:
    """The numbers that are too large for a statistic or for a chart."""
    keys = {r.quantity for r in summary if r.not_finite}
    pairs = [p for s in sessions for r in s.rows if r.in_statistics for p in r.pairs]
    keys |= {p.key for p in pairs if p.difference is not None and not _in_chart(p)}
    if not keys:
        return []
    titles = ", ".join(KEY_LABELS[k] for k in KEY_NAMES if k in keys)
    return [
        f"{titles}: a value is too large. A statistic that is not a finite number has an empty "
        "cell, and the charts do not show such a value."
    ]


def report_html(
    sessions: Sequence[ReferenceSession],
    summary: Sequence[SummaryRow],
    *,
    created_utc: str | None = None,
) -> str:
    """The HTML page: inline CSS and SVG, no script, no link to another file."""
    title = "FlopShot comparison with the reference launch monitor"
    made = (created_utc or datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")).replace(
        ".000000Z", "Z"
    )
    shots = [r for s in sessions for r in s.rows]
    with_values = sum(s.with_values for s in sessions)
    notes = []
    missing = sum(1 for r in shots if r.no_result)
    if missing:
        notes.append(
            f"{_count(missing, 'shot record')} with reference values, but without an analysis "
            "result that can be read: give the session to flopshot-analyse first."
        )
    empty = [s.name for s in sessions if not any(r.has_data for r in s.rows)]
    if empty:
        notes.append(f"No reference data in {', '.join(empty)}.")
    problems = sum(s.problems for s in sessions)
    if problems:
        notes.append(
            f"{_count(problems, 'record')} with a reference.json that has a problem or cannot be "
            "read: the column Note of the shot records gives the reason."
        )
    notes += _labels_notes(sessions)
    notes += _number_notes(sessions, summary)
    rule = (
        "A difference is FlopShot minus reference, in the unit and with the sign of FlopShot. The "
        "statistics use only the differences of a measured FlopShot value and a measured "
        "reference value (column n). A shot record with the report false trigger or bad capture "
        "does not count for any quantity. The next five columns give the shots that do not count: "
        "each shot is in one of them, the first one that applies in this sequence: with a report, "
        "no reference value, no FlopShot value, FlopShot estimated, reference calculated."
    )
    real = [s for s in sessions if not s.synthetic]
    synthetic = [s for s in sessions if s.synthetic]
    return (
        "<!DOCTYPE html>\n"
        '<html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{_e(title)}</title><style>{_CSS}{_MORE_CSS}</style></head>"
        f'<body><main class="viz-root"><h1>{_e(title)}</h1>'
        f'<p class="meta">Made {_e(made)} (UTC) by FlopShot {_e(__version__)}. '
        f"{_count(with_values, 'shot record')} with reference values in "
        f"{_count(len(sessions), 'session')}. The FlopShot values come from the best analysis "
        "result of each record (shot record format, section 12.2).</p>"
        + "".join(f'<p class="empty">{_e(n)}</p>' for n in notes)
        + _limits(sessions)
        + _sessions_part(sessions)
        + _offsets_part(offsets(sessions))
        + _part("Results", rule, real, [r for r in summary if not r.synthetic])
        + _part(
            "Results of the synthetic sessions",
            f"These are not real shots. They are not counted with the real sessions. {rule}",
            synthetic,
            [r for r in summary if r.synthetic],
        )
        + "<h2>Records with reference data</h2>"
        + (_shot_table(shots) if shots else '<p class="empty">No record.</p>')
        + f"<h2>Files</h2><ul><li>{SHOTS_CSV}</li><li>{SUMMARY_CSV}</li>"
        f"<li>{OFFSETS_CSV}</li><li>{REPORT_HTML}</li></ul>"
        "</main></body></html>\n"
    )


# ---------------------------------------------------------------- the files and the command


def write_report(
    sessions: Sequence[ReferenceSession], out: Path, *, created_utc: str | None = None
) -> list[Path]:
    """Write the four files into ``out`` (made if necessary). Returns the paths."""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    summary = summarise(sessions)
    files = {
        SHOTS_CSV: shots_csv(r for s in sessions for r in s.rows),
        SUMMARY_CSV: summary_csv(summary),
        OFFSETS_CSV: offsets_csv(offsets(sessions)),
        REPORT_HTML: report_html(sessions, summary, created_utc=created_utc),
    }
    for name, text in files.items():
        encoding = "utf-8-sig" if name.endswith(".csv") else "utf-8"
        _write_atomic(out / name, text.encode(encoding))
    return [out / name for name in files]


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog=PROG,
        description="Compare the shot data of FlopShot with the reference data of a second launch "
        "monitor (reference.json), for recorded and analysed sessions. It reads only files and "
        f"writes {SHOTS_CSV}, {SUMMARY_CSV}, {OFFSETS_CSV} and {REPORT_HTML}. It writes nothing "
        "into a session.",
    )
    p.add_argument("sessions", nargs="+", type=Path, help="one or more session folders")
    p.add_argument(
        "--out",
        type=Path,
        default=DEFAULT_OUT,
        help=f"the report folder, not in a session folder (./{DEFAULT_OUT})",
    )
    p.add_argument(
        "--utc",
        type=_utc,
        default=None,
        help="a fixed time for the report, ISO 8601, so that two runs give the same files "
        "(the computer time)",
    )
    return p


def main(argv: Sequence[str] | None = None) -> int:
    _safe_output()
    try:
        args = build_parser().parse_args(argv)
    except SystemExit as exc:  # argparse: a bad argument (2) or --help (0)
        return exc.code if isinstance(exc.code, int) else EXIT_BAD_ARGUMENT
    try:
        folders = checked_folders(args.sessions, args.out)
        sessions = [session_shots(s) for s in read_sessions(folders)]
    except BadArgumentError as exc:
        print(f"{PROG}: {exc}", file=sys.stderr)
        return EXIT_BAD_ARGUMENT
    except CompareError as exc:
        print(f"{PROG}: {exc}", file=sys.stderr)
        return EXIT_SESSION
    try:
        write_report(sessions, args.out, created_utc=args.utc)
    except OSError as exc:
        print(f"{PROG}: the report cannot be written: {exc}", file=sys.stderr)
        return EXIT_NO_RESULT
    missing = 0
    for s in sessions:
        print(
            f"Session {s.name}: {_count(s.shots, 'shot record')}, {s.with_values} with reference "
            f"values, {s.no_reading} with no reading, {s.without} without reference data.",
            flush=True,
        )
        for r in s.rows:
            missing += 1 if r.no_result else 0
            if r.note and (r.no_result or not r.has_data or not r.labels_read):
                print(f"record {r.record:04d}: {r.note}", flush=True)
        for row in session_offsets(s) if s.with_values else ():
            print(line(row), flush=True)
    print(f"Report: {args.out / REPORT_HTML}")
    return EXIT_NO_RESULT if missing else EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
