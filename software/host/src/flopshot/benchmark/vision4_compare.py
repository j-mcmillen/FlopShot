"""The command ``flopshot-benchmark-v4 compare``: one run of the benchmark of Vision 4 against a
baseline (issue #416; vision-design.md section 12.5.2).

    flopshot-benchmark-v4 compare --baseline <data folder> --data <data folder>
                                  [--doc <file.md>] [--json <file.json>] [--complete]

The check of the targets (``vision4.check``) has fixed limits: the errors can become larger
inside the limits and the check still passes, and a report whose check fails cannot show a new
fault. This command compares two reports shot by shot, thus it finds a change for the worse
(a regression) in the two cases.

It reads only ``shots.csv`` and ``run.json`` of the two data folders: no session, no image and no
``truth.json``. A file of before issue #416 has no ``analysis_ms``, no ``computer`` and no
``ambiguous_reasons`` (a run with the analysis 0.19.0 or later also does not have the last one):
what is not there is "not known", and "not known" is not a fault.

Which shots are compared:

- The identity of a shot is its profile, distance (0.01 m), set and record (``ShotKey``).
- A shot only in the run is "new". A shot only in the baseline is "not run".
- A shot with the same identity but another seed or another true value is "changed": the plan of
  the set is not the plan of the baseline. The two results are not of the same shot, thus they
  are not compared. The baseline must be made again.
- With ``--complete``, a shot that is "not run" or "changed" is a fault, and also a report that
  tells ``"complete": false`` in its ``run.json`` (the command ``run`` did not finish all its
  sessions). Without ``--complete``, such a report gives only a warning. A file without the key is
  "not known", which is not a fault.
- Without a shot to compare, the result is a fault: "no regression" would be an empty statement.

The rules and their limits are the constants below. They are first values: the owner decides them.
Each rule looks at one cell (one set at one profile and one distance); two rules also look at all
the compared shots.

The errors of the results from one camera and the uncertainties are not compared: only the status
and the count of the results from the two cameras show a change there.

Exit status: 0 no regression; 1 a regression, or a file that cannot be read or written; 2 a bad
argument.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import math
import sys
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from flopshot.benchmark.sessionrun import write_text_atomic
from flopshot.benchmark.targets import TARGETS
from flopshot.benchmark.vision4 import (
    DIFFICULT_SETS,
    KEY_NAMES,
    KEYS,
    MILESTONE_SETS,
    PROFILES,
)

PROG = "flopshot-benchmark-v4 compare"

# ---------------------------------------------------------------- the limits of a regression
#
# The same code on the same sessions gives the same values. Two things can change them with no
# fault of the code: the render (some pixels are different on another platform or another type of
# processor) and, for the time only, the computer and its load.
#
# "Measured" below: the committed tables of analysis 0.6.0 (sessions rendered on Windows) against
# those of analysis 0.7.0 (the same seeds, rendered on Linux), 3000 shots in 36 cells. This
# difference has the platform and also a change of the analysis, thus the noise of the platform
# alone is this or less.

#: Rule "error": the percentiles of |error| that the comparison gives (100: the largest).
PERCENTILES: tuple[int, ...] = (50, 90, 95, 100)
#: Rule "error": a percentile is a regression if it is larger by more than this part of the limit
#: of the target (1 % for the speed, 0.5 degrees for the angles) AND by more than the factor
#: ``ERROR_FACTOR``. The part is a floor: most errors are 0.01 of the limit or less, where a
#: large factor has no meaning. Measured, the largest increase of a cell in parts of the limit:
#: 50: 0.0006; 90: 0.0015; 95: 0.0039; the largest error: 0.018. Each floor is 2.5 times that or
#: more. The first floor of the 50th percentile was 0.0025. The tables of analysis 0.7.0 against a
#: run of the code of 25 December 2026 then gave two findings of the 50th percentile of the speed in
#: ``difficult-glare`` and ``difficult-round``, for 0.0107 to 0.0143 % and 0.0064 to 0.0092 %: a
#: change of 0.004 % of the ball speed or less, which has no meaning. Thus the floor of the 50th
#: percentile is that of the 90th and 95th. First value, the owner decides.
ERROR_FLOOR: dict[int, float] = {50: 0.01, 90: 0.01, 95: 0.01, 100: 0.05}
#: Rule "error": the factor. It is for the cells with large errors (the difficult sets), where the
#: floor is small against the error. Measured, the largest factor of a cell: 1.27 for the
#: percentiles and 1.79 for the largest error, each with an increase below one half of the floor.
ERROR_FACTOR: dict[int, float] = {50: 1.25, 90: 1.25, 95: 1.25, 100: 1.5}
#: Rule "error": with fewer shots than this in a cell, only the largest error is examined: the
#: 95th percentile of fewer than 20 shots is between the two largest errors, thus one shot decides.
PERCENTILE_MIN_SHOTS = 20

#: Rule "status": a shot that has a lower status than before in one of its values (``measured`` to
#: ``estimated``, or to no value). The permitted part of the shots of a cell, rounded up to a full
#: shot. Measured: 1 shot in 1 cell. The number is that of the rules 3 and 4 of the check
#: ("2 of 100 or fewer").
STATUS_LOST_CELL = 0.02
#: Rule "status": the permitted part of all the compared shots, rounded up: many cells can each
#: lose 1 or 2 shots. Measured: 1 of 3000. With analysis 0.6.0, 18 of 2400 shots (0.75 %) had
#: another result or another cause on another platform, for the better or for the worse: about one
#: half of them for the worse is 0.4 %.
STATUS_LOST_ALL = 0.005

#: Rule "measured outside": the permitted number of shots that have a ``measured`` value outside
#: its limit and did not have it before. 0: rule 1 of the check permits none, one shot shows a wrong
#: uncertainty. Measured: 0.
MEASURED_OUTSIDE_MAX = 0
#: Rule "lost": the permitted number of shots with a result from the two cameras before and
#: without it now. 0: measured 0 of 2984, also with the sessions of another platform.
LOST_MAX = 0
#: Rule "outside": the permitted number of shots from the two cameras (before and now) whose three
#: errors were inside the limits and are not now, whatever the status: an error is outside its limit
#: now, or a value is not there now (for example no ball speed because the flash spacing is
#: ambiguous, issue #415). The finding gives the two counts apart. 0: measured 0 of 2980. The
#: percentiles do not see such a shot well: 5 of 100 shots are above the 95th percentile.
OUTSIDE_MAX = 0
#: Rule "analysis error": the permitted number of shots with an error of the analysis (an
#: exception) that had none before. 0: an exception is a fault of the code, not noise.
ANALYSIS_ERROR_MAX = 0

#: Rule "time", relative: the median time of a cell divided by the median time of the sets of full
#: swings without objects of the same report. The quotient run / baseline of this number must be
#: this or less. The speed of the computer is not in it. The load is, because the cells run at
#: different moments: one session can be slower than the next one with the same code. 1.5 is a
#: choice: no report with ``analysis_ms`` existed when it was made. Two runs of the same code on
#: the same 5 sessions of 8 shots, with very different load, gave factors of 0.7 to 1.2 for the time
#: of a session (full seconds); in the other direction, 0.7 is 1.5.
#: On the same computer, the cell itself must also be slower, by ``TIME_FLOOR_MS`` or more: the
#: relative time of a cell also becomes larger when only the full swings become faster. On another
#: computer or a computer that is not known, the absolute times cannot be compared, thus there the
#: rule can give a finding for such a change.
TIME_RELATIVE_FACTOR = 1.5
#: Rule "time", absolute, for the same computer (the keys ``computer``, ``platform`` and ``jobs``
#: of ``run.json`` are known and equal): the median time run / baseline of the sets of full swings
#: must be this or less. It finds a change that makes all the shots slower, which the relative
#: rule cannot see. The same choice as above.
TIME_SAME_COMPUTER_FACTOR = 1.5
#: Rule "time", absolute, for another computer or a computer that is not known. The runners of
#: GitHub have different processors, and the small part of the benchmark took 91 s to 314 s on one
#: computer with different load (a factor of 3.5 for the render and the analysis together,
#: vision-design.md section 12.5.2). Thus only a large factor shows something.
TIME_OTHER_COMPUTER_FACTOR = 4.0
#: Rule "time": a cell needs this number of shots with a known time in the two reports. The first
#: shot of a process is slower (the first call of each step), and a median of a few shots shows it.
TIME_MIN_SHOTS = 10
#: Rule "time": the increase must also be this or more, in milliseconds: a factor of a short time
#: is noise.
TIME_FLOOR_MS = 50.0

#: The sets of the time reference: full swings without other objects.
TIME_REFERENCE_SETS: tuple[str, ...] = MILESTONE_SETS
#: Texts of ``computer.processor`` that name only the type of the processor
#: (``platform.processor()`` on Linux gives such a text): two different computers have the same one.
PROCESSOR_TYPES = frozenset({"x86_64", "amd64", "i386", "i686", "x86", "arm64", "aarch64"})
#: Two true values are the same if they differ by this part (or by this number) or less. The file
#: has 7 digits; the plan of a set gives the same truth on each platform.
SAME_TRUTH = 1e-4
#: The largest number of shots that one line of the text output names.
NAMES_MAX = 8

#: What the command does not compare, for the output.
NOT_COMPARED = (
    "the errors of the results from one camera and the uncertainties: only the status and the "
    "count of the results from the two cameras show a change there"
)

#: The text of the rule "outside".
OUTSIDE_TEXT = "from inside the three limits to outside or without a value"

_STATUS_RANK = {"measured": 2, "estimated": 1}
_UNITS = {k: TARGETS[k].unit for k in KEYS}


def limit_lines() -> list[str]:
    """Each rule with its limit, for the output."""

    def floors(key: str) -> str:
        t = TARGETS[key]
        return ", ".join(f"{_p_name(p)} {ERROR_FLOOR[p] * t.limit:g} {t.unit}" for p in PERCENTILES)

    factors = ", ".join(f"{_p_name(p)} {ERROR_FACTOR[p]:g}" for p in PERCENTILES)
    return [
        "error: a percentile of |error| of a cell is larger by more than the factor "
        f"({factors}) and by more than the floor (speed: {floors('ball_speed_mps')}; VLA and "
        f"HLA: {floors('vla_deg')}); fewer than {PERCENTILE_MIN_SHOTS} shots: only the largest",
        f"status: more than {STATUS_LOST_CELL * 100:g} % of the shots of a cell, or more than "
        f"{STATUS_LOST_ALL * 100:g} % of all the compared shots, with a lower status (rounded up "
        "to a full shot)",
        f"measured outside: more than {MEASURED_OUTSIDE_MAX} shots of a cell with a new "
        "`measured` value outside its limit",
        f"lost: more than {LOST_MAX} shots of a cell without the result from the two cameras "
        "that they had",
        f"outside: more than {OUTSIDE_MAX} shots of a cell {OUTSIDE_TEXT}",
        f"analysis error: more than {ANALYSIS_ERROR_MAX} shots of a cell with a new error of the "
        "analysis",
        f"time, relative: the median time of a cell against the sets of full swings of the same "
        f"report, run / baseline more than {TIME_RELATIVE_FACTOR:g}; on the same computer only if "
        f"the cell itself is also slower by {TIME_FLOOR_MS:g} ms or more; on another one or one "
        "that is not known this cannot be examined: faster full swings can also give this finding",
        "time, absolute: the median time of the sets of full swings, run / baseline more than "
        f"{TIME_SAME_COMPUTER_FACTOR:g} on the same computer, more than "
        f"{TIME_OTHER_COMPUTER_FACTOR:g} on another one or one that is not known",
        f"time: only with {TIME_MIN_SHOTS} known times or more and an increase of "
        f"{TIME_FLOOR_MS:g} ms or more",
    ]


# ---------------------------------------------------------------- the two reports


@dataclass(frozen=True, slots=True, order=True)
class ShotKey:
    """The identity of a shot in two reports."""

    profile: str
    distance_m: float
    set_name: str
    record: int

    @property
    def cell(self) -> CellKey:
        return CellKey(self.profile, self.distance_m, self.set_name)


@dataclass(frozen=True, slots=True, order=True)
class CellKey:
    profile: str
    distance_m: float
    set_name: str

    def text(self) -> str:
        return f"{self.profile} {self.distance_m:.2f} m {self.set_name}"


@dataclass(frozen=True, slots=True)
class ReportShot:
    """What the comparison reads of one row of ``shots.csv``. ``errors`` are signed; None: no
    value."""

    key: ShotKey
    seed: str
    two_cameras: bool
    analysis_error: str
    truths: tuple[float | None, ...]
    statuses: tuple[str, ...]
    errors: tuple[float | None, ...]
    analysis_ms: float | None

    def inside(self) -> bool:
        """Reading (a) of the benchmark: two cameras and the three errors inside the limits."""
        return self.two_cameras and all(
            e is not None and abs(e) < TARGETS[k].limit
            for k, e in zip(KEYS, self.errors, strict=True)
        )

    def outside_limit(self) -> bool:
        """One of the errors is not inside its limit, whatever the status."""
        return any(
            e is not None and abs(e) >= TARGETS[k].limit
            for k, e in zip(KEYS, self.errors, strict=True)
        )

    def absent(self) -> tuple[str, ...]:
        """The keys without a value."""
        return tuple(k for k, e in zip(KEYS, self.errors, strict=True) if e is None)

    def measured_outside(self) -> tuple[str, ...]:
        """The keys with a ``measured`` value outside its limit (rule 1 of the check)."""
        return tuple(
            k
            for k, s, e in zip(KEYS, self.statuses, self.errors, strict=True)
            if self.two_cameras and s == "measured" and e is not None and abs(e) >= TARGETS[k].limit
        )


@dataclass(frozen=True, slots=True)
class Report:
    folder: str
    shots: dict[ShotKey, ReportShot]
    meta: dict[str, Any]


def _num(text: str) -> float | None:
    """The number of a field; None for an empty field and for a number that is not finite. Another
    text raises ``ValueError``."""
    if not text.strip():
        return None
    f = float(text)
    return f if math.isfinite(f) else None


def read_shots(text: str) -> dict[ShotKey, ReportShot]:
    """The shots of a ``shots.csv``. Raises ``ValueError`` for a missing column, a row that is
    shorter than the header, a text in place of a number, and two rows of the same shot."""
    reader = csv.DictReader(io.StringIO(text))
    needed = ["profile", "distance_m", "set", "record", "two_cameras"]
    needed += [f"{k}_{f}" for k in KEYS for f in ("truth", "status", "error")]
    missing = [c for c in needed if c not in (reader.fieldnames or ())]
    if missing:
        raise ValueError(f"shots.csv has no column {', '.join(missing)}")
    out: dict[ShotKey, ReportShot] = {}
    for row in reader:
        where = f"shots.csv line {reader.line_num}"
        if any(v is None for v in row.values()):
            raise ValueError(f"{where}: the row is shorter than the header")
        try:
            distance = round(float(row["distance_m"]), 2)
            key = ShotKey(row["profile"], distance, row["set"], int(row["record"]))
            shot = ReportShot(
                key=key,
                seed=row.get("session_seed", ""),
                two_cameras=row["two_cameras"] == "yes",
                analysis_error=row.get("analysis_error", ""),
                truths=tuple(_num(row[f"{k}_truth"]) for k in KEYS),
                statuses=tuple(row[f"{k}_status"] or "none" for k in KEYS),
                errors=tuple(_num(row[f"{k}_error"]) for k in KEYS),
                analysis_ms=_num(row.get("analysis_ms", "")),
            )
        except ValueError as exc:
            raise ValueError(f"{where}: {exc}") from exc
        if key in out:
            raise ValueError(f"{where}: two rows of {key.cell.text()}, record {key.record}")
        out[key] = shot
    return out


def read_report(folder: Path) -> Report:
    """Raises ``OSError`` or ``ValueError`` if a file cannot be read."""
    folder = Path(folder)
    try:
        shots = read_shots((folder / "shots.csv").read_text(encoding="utf-8"))
        meta = json.loads((folder / "run.json").read_text(encoding="utf-8"))
    except csv.Error as exc:
        raise ValueError(f"{folder}: {exc}") from exc
    except ValueError as exc:
        raise ValueError(f"{folder}: {exc}") from exc
    if not isinstance(meta, dict):
        raise ValueError(f"{folder}: run.json is not an object")
    return Report(str(folder), shots, meta)


# ---------------------------------------------------------------- the comparison


@dataclass(frozen=True, slots=True)
class ValueRow:
    """One value of one cell. The percentiles are of |error| of the shots that have the value
    from the two cameras in the two reports (``shots``), thus the two sides have the same shots. A
    shot that has no value any more is in the rules "lost", "outside" and "status". The keys of
    the percentiles are ``PERCENTILES``; None: no such shot."""

    key: str
    shots: int
    baseline: dict[int, float | None]
    run: dict[int, float | None]
    #: The changes of status of the compared shots, for example ``measured to estimated``.
    status_changes: dict[str, int]


@dataclass(frozen=True, slots=True)
class TimeRow:
    """The median ``analysis_ms`` of the shots with a known time in the two reports. None: not
    known. ``ratio``: run / baseline. ``relative``: ``ratio`` divided by the ratio of the sets of
    full swings without objects."""

    shots: int
    baseline_ms: float | None
    run_ms: float | None
    ratio: float | None
    relative: float | None = None


@dataclass(frozen=True, slots=True)
class CellCompare:
    cell: CellKey
    shots: int
    values: tuple[ValueRow, ...]
    #: The records of the shots.
    lost: tuple[int, ...]
    gained: tuple[int, ...]
    status_lost: tuple[int, ...]
    status_gained: tuple[int, ...]
    measured_outside: tuple[int, ...]
    #: The shots of the rule "outside": ``outside_limit`` and ``value_lost`` together.
    outside: tuple[int, ...]
    #: The shots of ``outside`` with an error outside its limit now (also if another value is not
    #: there now).
    outside_limit: tuple[int, ...]
    #: The other shots of ``outside``: a value is not there now, and no error is outside its limit.
    value_lost: tuple[int, ...]
    #: The number of the shots of ``value_lost`` for each value that is not there now.
    value_lost_keys: dict[str, int]
    analysis_errors: tuple[int, ...]
    time: TimeRow


@dataclass(frozen=True, slots=True)
class Finding:
    """One regression or fault: the rule, the place and the text with the numbers."""

    rule: str
    where: str
    text: str


@dataclass(frozen=True, slots=True)
class Comparison:
    baseline: dict[str, Any]
    run: dict[str, Any]
    complete: bool
    compared: int
    new: dict[str, int]
    not_run: dict[str, int]
    changed: dict[str, int]
    same_computer: bool
    cells: tuple[CellCompare, ...]
    #: The time of all the compared shots of the sets of full swings without objects.
    reference: TimeRow
    findings: tuple[Finding, ...] = field(default=())

    @property
    def ok(self) -> bool:
        return not self.findings


def _same_shot(a: ReportShot, b: ReportShot) -> bool:
    if a.seed and b.seed and a.seed != b.seed:
        return False
    return all(
        x is None or y is None or math.isclose(x, y, rel_tol=SAME_TRUTH, abs_tol=SAME_TRUTH)
        for x, y in zip(a.truths, b.truths, strict=True)
    )


def _cell_order(c: CellKey) -> tuple[Any, ...]:
    sets = MILESTONE_SETS + DIFFICULT_SETS
    p = PROFILES.index(c.profile) if c.profile in PROFILES else len(PROFILES)
    s = sets.index(c.set_name) if c.set_name in sets else len(sets)
    return (p, c.profile, c.distance_m, s, c.set_name)


def _count_cells(keys: Iterable[ShotKey]) -> dict[str, int]:
    out: dict[CellKey, int] = {}
    for k in keys:
        out[k.cell] = out.get(k.cell, 0) + 1
    return {c.text(): out[c] for c in sorted(out, key=_cell_order)}


def _percentiles(errors: Sequence[float]) -> dict[int, float | None]:
    if not errors:
        return dict.fromkeys(PERCENTILES)
    a = np.abs(np.asarray(errors, dtype=np.float64))
    return {p: float(np.percentile(a, p)) for p in PERCENTILES}


def _rank(status: str) -> int:
    return _STATUS_RANK.get(status, 0)


Pair = tuple[ReportShot, ReportShot]


def _value_row(i: int, pairs: Sequence[Pair]) -> ValueRow:
    before: list[float] = []
    now: list[float] = []
    changes: dict[str, int] = {}
    for a, b in pairs:
        x, y = a.errors[i], b.errors[i]
        if a.two_cameras and b.two_cameras and x is not None and y is not None:
            before.append(x)
            now.append(y)
        if a.statuses[i] != b.statuses[i]:
            name = f"{a.statuses[i]} to {b.statuses[i]}"
            changes[name] = changes.get(name, 0) + 1
    return ValueRow(
        KEYS[i], len(now), _percentiles(before), _percentiles(now), dict(sorted(changes.items()))
    )


def _time_row(pairs: Sequence[Pair], reference: float | None = None) -> TimeRow:
    known = [
        (a.analysis_ms, b.analysis_ms)
        for a, b in pairs
        if a.analysis_ms is not None and b.analysis_ms is not None
    ]
    if not known:
        return TimeRow(0, None, None, None)
    before = float(np.median([a for a, _ in known]))
    now = float(np.median([b for _, b in known]))
    ratio = now / before if before > 0.0 else None
    relative = ratio / reference if ratio is not None and reference else None
    return TimeRow(len(known), before, now, ratio, relative)


def _cell_compare(cell: CellKey, pairs: Sequence[Pair], reference: float | None) -> CellCompare:
    def records(test: Any) -> tuple[int, ...]:
        return tuple(b.key.record for a, b in pairs if test(a, b))

    def lost(a: ReportShot, b: ReportShot) -> bool:
        return a.two_cameras and not b.two_cameras

    def lower(a: ReportShot, b: ReportShot) -> bool:
        return any(_rank(y) < _rank(x) for x, y in zip(a.statuses, b.statuses, strict=True))

    def outside(a: ReportShot, b: ReportShot) -> bool:
        return b.two_cameras and a.inside() and not b.inside()

    absent = [k for a, b in pairs if outside(a, b) and not b.outside_limit() for k in b.absent()]
    return CellCompare(
        cell=cell,
        shots=len(pairs),
        values=tuple(_value_row(i, pairs) for i in range(len(KEYS))),
        lost=records(lost),
        gained=records(lambda a, b: lost(b, a)),
        # A lost shot is in the rule "lost" only: its values have a lower status in each case.
        status_lost=records(lambda a, b: lower(a, b) and not lost(a, b)),
        status_gained=records(lambda a, b: lower(b, a) and not lost(b, a)),
        measured_outside=records(
            lambda a, b: bool(set(b.measured_outside()) - set(a.measured_outside()))
        ),
        outside=records(outside),
        outside_limit=records(lambda a, b: outside(a, b) and b.outside_limit()),
        value_lost=records(lambda a, b: outside(a, b) and not b.outside_limit()),
        value_lost_keys={k: absent.count(k) for k in KEYS if k in absent},
        analysis_errors=records(lambda a, b: bool(b.analysis_error) and not a.analysis_error),
        time=_time_row(pairs, reference),
    )


def same_computer(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """True only if the two reports tell the same computer, platform and number of processes. A
    processor that is not known, or of which only the type is known (``PROCESSOR_TYPES``), is
    never the same."""
    ca, cb = a.get("computer"), b.get("computer")
    if not isinstance(ca, dict):
        return False
    processor = str(ca.get("processor") or "").strip().lower()
    if not processor or processor in PROCESSOR_TYPES:
        return False
    return ca == cb and all(a.get(k) == b.get(k) for k in ("platform", "jobs"))


def _p_name(p: int) -> str:
    return "largest" if p == 100 else f"p{p}"


def _records(records: Sequence[int]) -> str:
    more = len(records) - NAMES_MAX
    text = ", ".join(str(r) for r in records[:NAMES_MAX])
    return f"records {text}" + (f" and {more} more" if more > 0 else "")


def _error_findings(c: CellCompare) -> list[Finding]:
    out = []
    for v in c.values:
        for p in PERCENTILES:
            before, now = v.baseline[p], v.run[p]
            if before is None or now is None or (p != 100 and v.shots < PERCENTILE_MIN_SHOTS):
                continue
            floor = ERROR_FLOOR[p] * TARGETS[v.key].limit
            if now > before * ERROR_FACTOR[p] and now - before > floor:
                out.append(
                    Finding(
                        "error",
                        c.cell.text(),
                        f"{KEY_NAMES[v.key]}, {_p_name(p)} of |error| of {v.shots} shots: "
                        f"{before:.4g} to {now:.4g} {_UNITS[v.key]}",
                    )
                )
    return out


def _outside_counts(c: CellCompare) -> str:
    """The two counts of the rule "outside", with the names of the values that are not there."""
    names = ", ".join(f"{KEY_NAMES[k]}: {n}" for k, n in c.value_lost_keys.items())
    return f"; outside a limit: {len(c.outside_limit)}, without a value: {len(c.value_lost)}" + (
        f" ({names})" if names else ""
    )


def _count_findings(c: CellCompare) -> list[Finding]:
    rules = (
        ("lost", c.lost, LOST_MAX, "no result from the two cameras any more"),
        ("outside", c.outside, OUTSIDE_MAX, OUTSIDE_TEXT),
        (
            "measured outside",
            c.measured_outside,
            MEASURED_OUTSIDE_MAX,
            "a new `measured` value outside its limit",
        ),
        ("analysis error", c.analysis_errors, ANALYSIS_ERROR_MAX, "a new error of the analysis"),
        (
            "status",
            c.status_lost,
            math.ceil(STATUS_LOST_CELL * c.shots - 1e-9),
            "a value with a lower status",
        ),
    )
    return [
        Finding(
            rule,
            c.cell.text(),
            f"{text}: {len(records)} of {c.shots} shots, permitted {allowed} ({_records(records)})"
            + (_outside_counts(c) if rule == "outside" else ""),
        )
        for rule, records, allowed, text in rules
        if len(records) > allowed
    ]


def _too_slow(t: TimeRow, factor: float | None, limit: float) -> bool:
    """``factor`` (the ratio or the relative ratio) is more than ``limit``, and the increase that
    it stands for is more than the floor."""
    if t.shots < TIME_MIN_SHOTS or factor is None or t.baseline_ms is None:
        return False
    return factor > limit and (factor - 1.0) * t.baseline_ms >= TIME_FLOOR_MS


def _relative_too_slow(t: TimeRow, same: bool) -> bool:
    """The rule "time", relative. On the same computer the cell itself must also be slower: if only
    the full swings become faster, the relative time of each other cell is larger with no fault. On
    another computer the time of the cell itself tells nothing."""
    if not _too_slow(t, t.relative, TIME_RELATIVE_FACTOR):
        return False
    if not same or t.baseline_ms is None or t.run_ms is None:
        return True
    return t.run_ms > t.baseline_ms and t.run_ms - t.baseline_ms >= TIME_FLOOR_MS


def _time_findings(
    cells: Sequence[CellCompare], reference: TimeRow, same: bool, relative_known: bool
) -> list[Finding]:
    limit = TIME_SAME_COMPUTER_FACTOR if same else TIME_OTHER_COMPUTER_FACTOR
    computer = "the same computer" if same else "another computer, or one that is not known"

    def absolute(where: str, t: TimeRow) -> list[Finding]:
        if not _too_slow(t, t.ratio, limit):
            return []
        return [
            Finding(
                "time",
                where,
                f"median {t.baseline_ms:.0f} to {t.run_ms:.0f} ms, x {t.ratio:.2f} "
                f"(permitted {limit:g}: {computer})",
            )
        ]

    out = absolute("the sets of full swings", reference)
    for c in cells:
        t = c.time
        if not relative_known:
            # No reference (for example a run with only other sets): the time of the cell itself.
            if c.cell.set_name not in TIME_REFERENCE_SETS:
                out += absolute(c.cell.text(), t)
        elif _relative_too_slow(t, same):
            out.append(
                Finding(
                    "time",
                    c.cell.text(),
                    f"median {t.baseline_ms:.0f} to {t.run_ms:.0f} ms, relative to the sets of "
                    f"full swings x {t.relative:.2f} "
                    f"(permitted {TIME_RELATIVE_FACTOR:g}: {computer})",
                )
            )
    return out


#: The text of a report with ``"complete": false``.
NOT_COMPLETE = (
    "not complete (`complete` is false in run.json): not all the sessions of its plan are in it"
)


def _complete(meta: dict[str, Any]) -> bool | None:
    """``complete`` of ``run.json``. None: not known (no such key, or not true or false)."""
    v = meta.get("complete")
    return v if isinstance(v, bool) else None


def _not_complete(baseline: dict[str, Any], run: dict[str, Any]) -> list[str]:
    """The names of the reports that tell that they are not complete."""
    return [
        name
        for name, meta in (("the baseline", baseline), ("the run", run))
        if _complete(meta) is False
    ]


def _describe(r: Report) -> dict[str, Any]:
    m = r.meta
    names = ("commit", "created_utc", "part", "complete", "versions", "platform", "jobs")
    return {
        "folder": r.folder,
        "shots": len(r.shots),
        **{n: m.get(n) for n in (*names, "computer", "note")},
    }


def compare(baseline: Report, run: Report, *, complete: bool = False) -> Comparison:
    """The comparison of the two reports, with the regressions (``findings``)."""
    both = [k for k in run.shots if k in baseline.shots]
    pairs = [(baseline.shots[k], run.shots[k]) for k in both]
    changed = [b.key for a, b in pairs if not _same_shot(a, b)]
    pairs = [(a, b) for a, b in pairs if _same_shot(a, b)]
    new = _count_cells(k for k in run.shots if k not in baseline.shots)
    not_run = _count_cells(k for k in baseline.shots if k not in run.shots)
    changed_cells = _count_cells(changed)

    by_cell: dict[CellKey, list[Pair]] = {}
    for a, b in sorted(pairs, key=lambda p: p[0].key):
        by_cell.setdefault(a.key.cell, []).append((a, b))
    reference = _time_row([p for p in pairs if p[0].key.set_name in TIME_REFERENCE_SETS])
    relative_known = reference.shots >= TIME_MIN_SHOTS and bool(reference.ratio)
    ref = reference.ratio if relative_known else None
    cells = tuple(_cell_compare(c, by_cell[c], ref) for c in sorted(by_cell, key=_cell_order))
    same = same_computer(baseline.meta, run.meta)

    findings: list[Finding] = []
    if not pairs:
        findings.append(
            Finding("no shots", "all the shots", "the two reports have no shot to compare")
        )
    if complete:
        findings += [
            Finding("not complete", name, f"the report is {NOT_COMPLETE}")
            for name in _not_complete(baseline.meta, run.meta)
        ]
        for rule, counts, text in (
            ("not run", not_run, "in the baseline, not in the run"),
            ("changed", changed_cells, "another seed or another true value than in the baseline"),
        ):
            findings += [Finding(rule, c, f"{n} shots {text}") for c, n in counts.items()]
    for c in cells:
        findings += _count_findings(c)
        findings += _error_findings(c)
    n = sum(len(c.status_lost) for c in cells)
    allowed = math.ceil(STATUS_LOST_ALL * len(pairs) - 1e-9)
    if n > allowed:
        findings.append(
            Finding(
                "status",
                "all the shots",
                f"a value with a lower status: {n} of {len(pairs)} shots, permitted {allowed}",
            )
        )
    findings += _time_findings(cells, reference, same, relative_known)
    return Comparison(
        baseline=_describe(baseline),
        run=_describe(run),
        complete=complete,
        compared=len(pairs),
        new=new,
        not_run=not_run,
        changed=changed_cells,
        same_computer=same,
        cells=cells,
        reference=reference,
        findings=tuple(findings),
    )


# ---------------------------------------------------------------- the output


def _known(v: Any) -> str:
    return "not known" if v is None or v == "" else str(v)


def _complete_text(d: dict[str, Any]) -> str:
    """``complete`` of ``run.json``: yes, no or not known (a file without the key)."""
    return {True: "yes", False: "no"}.get(_complete(d), "not known")


def _warnings(c: Comparison) -> list[str]:
    """A report that is not complete, when that is not a fault (without ``--complete``)."""
    if c.complete:
        return []
    return [f"{name} is {NOT_COMPLETE}" for name in _not_complete(c.baseline, c.run)]


def versions_text(versions: Any) -> str:
    """For example ``analysis 0.7.0, settings 0.8.0, detector classic 1.6.0 (3000 shots)``."""
    if not isinstance(versions, list) or not versions:
        return "not known"
    return "; ".join(
        f"analysis {_known(v.get('analysis_version'))}, settings "
        f"{_known(v.get('settings_version'))}, detector {_known(v.get('detector'))} "
        f"{_known(v.get('detector_version'))} ({_known(v.get('shots'))} shots)"
        for v in versions
        if isinstance(v, dict)
    )


def _computer_text(d: dict[str, Any]) -> str:
    c = d["computer"] if isinstance(d["computer"], dict) else {}
    return (
        f"{_known(d['platform'])}; processor {_known(c.get('processor'))}, "
        f"{_known(c.get('cpu_count'))} threads; {_known(d['jobs'])} processes"
    )


def _counts_text(counts: dict[str, int]) -> str:
    total = sum(counts.values())
    if not total:
        return "0"
    sets = ", ".join(f"{c}: {n}" for c, n in list(counts.items())[:NAMES_MAX])
    more = len(counts) - NAMES_MAX
    return f"{total} ({sets}" + (f" and {more} more rows)" if more > 0 else ")")


def _g(v: float | None) -> str:
    return "-" if v is None else f"{v:.3g}"


def _time_text(t: TimeRow) -> str:
    if t.ratio is None:
        return "not known"
    text = f"{t.baseline_ms:.0f} to {t.run_ms:.0f} ms, x {t.ratio:.2f}"
    return text + (f", relative x {t.relative:.2f}" if t.relative is not None else "")


def result_text(c: Comparison) -> str:
    if c.ok:
        return f"no regression ({c.compared} shots compared)"
    return f"regression, findings: {len(c.findings)} ({c.compared} shots compared)"


def text_output(c: Comparison) -> str:
    lines = []
    for name, d in (("Baseline", c.baseline), ("Run", c.run)):
        lines += [
            f"{name}: {d['folder']} ({d['shots']} shots, commit {_known(d['commit'])})",
            f"  {versions_text(d['versions'])}",
            f"  {_computer_text(d)}",
            f"  complete: {_complete_text(d)}",
        ]
    lines += [f"WARNING: {t}" for t in _warnings(c)]
    lines += [
        f"Compared: {c.compared} shots. New: {_counts_text(c.new)}. "
        f"Not run: {_counts_text(c.not_run)}. Changed: {_counts_text(c.changed)}.",
        "",
        "Each row: the 95th percentile and the largest |error| (speed %, VLA and HLA degrees), "
        "baseline to run.",
    ]
    for cell in c.cells:
        values = "; ".join(
            f"{KEY_NAMES[v.key]} {_g(v.baseline[95])} to {_g(v.run[95])}, largest "
            f"{_g(v.baseline[100])} to {_g(v.run[100])}"
            for v in cell.values
        )
        lines += [
            f"{cell.cell.text()}: {cell.shots} shots; lost {len(cell.lost)}, gained "
            f"{len(cell.gained)}; status lower {len(cell.status_lost)}, higher "
            f"{len(cell.status_gained)}; time {_time_text(cell.time)}",
            f"  {values}",
        ]
    lines += [
        "",
        f"Time of the sets of full swings: {_time_text(c.reference)} "
        f"({'the same computer' if c.same_computer else 'not known as the same computer'}).",
        "",
        "Rules (a regression is):",
        *(f"  {t}" for t in limit_lines()),
        f"Not compared: {NOT_COMPARED}.",
        "",
        *(f"REGRESSION {f.rule}: {f.where}: {f.text}" for f in c.findings),
        f"Comparison with the baseline: {result_text(c)}",
    ]
    return "\n".join(lines) + "\n"


def _table(head: Sequence[str], rows: Iterable[Sequence[Any]]) -> list[str]:
    def line(cells: Iterable[Any]) -> str:
        return "| " + " | ".join(str(x).replace("|", "\\|") for x in cells) + " |"

    return [line(head), "| " + " | ".join("---" for _ in head) + " |", *map(line, rows), ""]


def markdown(c: Comparison) -> str:
    b, r = c.baseline, c.run
    lines = [
        "# Comparison of the benchmark of Vision 4 with the baseline",
        "",
        "Made by `flopshot-benchmark-v4 compare`. Do not change this file by hand.",
        "",
        f"**Result: {result_text(c)}.**",
        "",
    ]
    if c.findings:
        lines += _table(
            ("Rule", "Set, profile, distance", "Finding"),
            [(f.rule, f.where, f.text) for f in c.findings],
        )
    for t in _warnings(c):
        lines += [f"**Warning: {t}.**", ""]
    lines += _table(
        ("", "Baseline", "Run"),
        [
            ("Versions", versions_text(b["versions"]), versions_text(r["versions"])),
            ("Commit", _known(b["commit"]), _known(r["commit"])),
            ("Made (UTC)", _known(b["created_utc"]), _known(r["created_utc"])),
            ("Computer", _computer_text(b), _computer_text(r)),
            ("Shots", b["shots"], r["shots"]),
            ("Complete", _complete_text(b), _complete_text(r)),
            ("Note", _known(b["note"]), _known(r["note"])),
        ],
    )
    lines += [
        f"Shots compared: {c.compared}.",
        "",
        f"- New (only in the run): {_counts_text(c.new)}",
        f"- Not run (only in the baseline): {_counts_text(c.not_run)}",
        f"- Changed (another seed or true value, not compared): {_counts_text(c.changed)}",
        "- A shot that is not run or changed, or a report that is not complete, is a fault: "
        + ("yes" if c.complete else "no"),
        "",
        "## Shots and time",
        "",
        "Lost and gained: the result from the two cameras. Status: the shots with a lower or a "
        "higher status in one of the three values. Time: the median time of the analysis of one "
        "shot, run / baseline; relative: against the sets of full swings of the same report. "
        'Outside a limit, without a value: the two parts of the rule "outside" (a shot of the two '
        "parts is only in the first).",
        "",
    ]
    cells = [(x, (x.cell.profile, f"{x.cell.distance_m:.2f}", x.cell.set_name)) for x in c.cells]
    lines += _table(
        (
            *("Profile", "Distance m", "Set", "Shots", "Lost", "Gained", "Status lower"),
            *("Status higher", "Measured outside", "Outside a limit"),
            *("Without a value", "Analysis errors", "Time"),
        ),
        [
            (
                *name,
                x.shots,
                len(x.lost),
                len(x.gained),
                len(x.status_lost),
                len(x.status_gained),
                len(x.measured_outside),
                len(x.outside_limit),
                len(x.value_lost),
                len(x.analysis_errors),
                _time_text(x.time),
            )
            for x, name in cells
        ],
    )
    lines += [
        f"All the sets of full swings: {_time_text(c.reference)}. The two reports "
        + ("are" if c.same_computer else "are not known to be")
        + " from the same computer.",
        "",
        "## Errors",
        "",
        "The percentiles of |error| of the shots that have the value from the two cameras in the "
        "two reports, baseline to run. The speed is in percent, the angles in degrees.",
        "",
    ]
    lines += _table(
        (
            *("Profile", "Distance m", "Set", "Value", "Shots"),
            *(_p_name(p) for p in PERCENTILES),
            "Changes of status",
        ),
        [
            (
                *name,
                KEY_NAMES[v.key],
                v.shots,
                *(f"{_g(v.baseline[p])} to {_g(v.run[p])}" for p in PERCENTILES),
                ", ".join(f"{t}: {n}" for t, n in v.status_changes.items()) or "none",
            )
            for x, name in cells
            for v in x.values
        ],
    )
    worse = [
        (*name, kind, ", ".join(map(str, records)))
        for x, name in cells
        for kind, records in (
            ("lost", x.lost),
            ("status lower", x.status_lost),
            ("measured outside", x.measured_outside),
            ("outside a limit", x.outside_limit),
            ("without a value", x.value_lost),
            ("analysis error", x.analysis_errors),
        )
        if records
    ]
    lines += ["## Shots with a worse result", ""]
    lines += (
        _table(("Profile", "Distance m", "Set", "Change", "Records"), worse)
        if worse
        else ["None.", ""]
    )
    lines += ["## Rules", "", "A regression is:", "", *(f"- {t}" for t in limit_lines()), ""]
    lines += [f"Not compared: {NOT_COMPARED}.", ""]
    return "\n".join(lines)


def json_output(c: Comparison) -> str:
    data = {"ok": c.ok, **asdict(c), "limits": limit_lines(), "not_compared": NOT_COMPARED}
    return json.dumps(data, indent=1, sort_keys=True, allow_nan=False) + "\n"


# ---------------------------------------------------------------- the command


def add_arguments(p: argparse.ArgumentParser) -> None:
    p.add_argument("--baseline", type=Path, required=True, help="the data folder of the baseline")
    p.add_argument("--data", type=Path, required=True, help="the data folder of the run")
    p.add_argument("--doc", type=Path, default=None, help="write the comparison as Markdown here")
    p.add_argument("--json", type=Path, default=None, help="write the comparison as JSON here")
    p.add_argument(
        "--complete",
        action="store_true",
        help="for a full run: a shot of the baseline that the run does not have, or has with "
        "another plan, is a fault, and also a report that is not complete",
    )


def add_parser(sub: Any) -> argparse.ArgumentParser:
    """Add the subcommand ``compare`` to ``sub`` (the value of ``add_subparsers``)."""
    p = sub.add_parser("compare", help="compare a run with a baseline and find a regression")
    add_arguments(p)
    return p


def run(args: argparse.Namespace) -> int:
    try:
        baseline = read_report(args.baseline)
        data = read_report(args.data)
    except (OSError, ValueError) as exc:
        print(f"{PROG}: cannot read the data tables: {exc}", file=sys.stderr)
        return 1
    result = compare(baseline, data, complete=args.complete)
    print(text_output(result), end="")
    try:
        for path, make in ((args.doc, markdown), (args.json, json_output)):
            if path is not None:
                path.parent.mkdir(parents=True, exist_ok=True)
                write_text_atomic(path, make(result))
    except OSError as exc:
        print(f"{PROG}: a file cannot be written: {exc}", file=sys.stderr)
        return 1
    return 0 if result.ok else 1


def main(argv: Sequence[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog=PROG, description="Compare two reports of the benchmark.")
    add_arguments(p)
    return run(p.parse_args(argv))


__all__ = [
    "CellCompare",
    "CellKey",
    "Comparison",
    "Finding",
    "Report",
    "ReportShot",
    "ShotKey",
    "TimeRow",
    "ValueRow",
    "add_parser",
    "compare",
    "json_output",
    "limit_lines",
    "main",
    "markdown",
    "read_report",
    "read_shots",
    "run",
    "same_computer",
    "text_output",
]


if __name__ == "__main__":
    raise SystemExit(main())
