"""The evaluation of the radar club detectors on a radar bench set (issue #413).

Each detector runs on each case at each point of its parameter grid and at some block phases
(the start of the blocks relative to the data; on the board it is random). One such run gives
one class for a swing, from its FIRST detection only: in the firmware one detection disarms the
detector. ``software/docs/radar-detector-bench.md`` is the specification.

``evaluate`` gives an object for JSON with all the numbers. ``report_markdown`` makes the text.

THE DATA OF A SET IS A MODEL. A result does not prove that a detector operates on the board.
"""

from __future__ import annotations

import csv
import hashlib
import json
import math
import os
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from flopshot.radarbench.format import KINDS, SET_FILE, SWING_KINDS, BenchCase, BenchSet
from flopshot.radarbench.replay import Detector, ParameterError, Params, Replayer, Run

FORMAT_NAME = "flopshot-radar-bench-report"
FORMAT_VERSION = 1

#: First values, a decision of the owner. The minimum: the default flash pattern needs
#: approximately 3.5 ms before the impact plus ``flash_delay_us``. The maximum: approximately the
#: length of the default flash sequence (7 x 1750 us).
LEAD_MIN_MS = 4.0
LEAD_MAX_MS = 12.0
PHASES = 8

IN_TIME, LATE, EARLY, FALSE, AFTER_IMPACT, MISSED = CLASSES = (
    "in_time",
    "late",
    "early",
    "false",
    "after_impact",
    "missed",
)
NO_VALUE = "(no value)"


def classify(
    first_us: float | None, case: BenchCase, lead_min_ms: float, lead_max_ms: float
) -> tuple[str, float | None]:
    """The class of a swing from the time of its first detection, and the lead in ms.

    The lead is ``impact_us`` minus the time of the detection. A detection before the start of
    the downswing is ``false`` for each lead. If ``swing_from_us`` is not known, the start of the
    first movement takes its place.
    """
    assert case.impact_us is not None
    if first_us is None:
        return MISSED, None
    lead = (case.impact_us - first_us) / 1000.0
    start = case.swing_from_us if case.swing_from_us is not None else case.motion_from_us
    if start is not None and first_us < start:
        return FALSE, lead
    if lead <= 0:
        return AFTER_IMPACT, lead
    if lead < lead_min_ms:
        return LATE, lead
    return (IN_TIME if lead <= lead_max_ms else EARLY), lead


# ---------------------------------------------------------------- groups


@dataclass(frozen=True, slots=True)
class GroupBy:
    """Groups of the swings by one value of ``params``. ``edges``: the limits of the bins of a
    number. Without them, 6 or fewer different values give one group each, and more give 4 bins
    of the same width."""

    key: str
    edges: tuple[float, ...] = ()

    def labels(self, cases: Sequence[BenchCase]) -> list[str]:
        """The label of each case. The texts are in ``order`` for the report."""
        return [self._names(cases)[1](case) for case in cases]

    def order(self, cases: Sequence[BenchCase]) -> list[str]:
        used = set(self.labels(cases))
        return [name for name in self._names(cases)[0] if name in used]

    def _names(self, cases: Sequence[BenchCase]) -> tuple[list[str], Callable[[BenchCase], str]]:
        values = [case.params.get(self.key) for case in cases]
        numbers = [float(v) for v in values if _is_number(v)]
        edges = sorted(self.edges)
        if not edges and len(set(numbers)) > 6:
            lo, hi = min(numbers), max(numbers)
            edges = [lo + (hi - lo) * k / 4 for k in (1, 2, 3)]
        bins = []
        if edges:
            bins = [f"less than {edges[0]:g}"]
            bins += [f"{a:g} to {b:g}" for a, b in zip(edges, edges[1:], strict=False)]
            bins += [f"{edges[-1]:g} or more"]
        single = [f"{v:g}" for v in sorted(set(numbers))]
        texts = sorted({str(v) for v in values if v is not None and not _is_number(v)})

        def label(case: BenchCase) -> str:
            v = case.params.get(self.key)
            if v is None:
                return NO_VALUE
            if not _is_number(v):
                return str(v)
            return bins[int(np.searchsorted(edges, float(v), "right"))] if bins else f"{v:g}"

        return [*(bins or single), *texts, NO_VALUE], label


def _is_number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


# ---------------------------------------------------------------- evaluation


@dataclass(frozen=True, slots=True)
class _Runs:
    """The runs of one parameter point: arrays of the shape (phases, cases)."""

    cls: np.ndarray  # index in CLASSES; -1 for a case that is not a swing
    first_us: np.ndarray  # nan: no detection
    lead_ms: np.ndarray  # nan: no detection, or not a swing
    count: np.ndarray  # number of all detections


def _swing_numbers(runs: _Runs, mask: np.ndarray) -> dict[str, Any]:
    cls = runs.cls[:, mask]
    total = cls.size
    counts = {name: int((cls == k).sum()) for k, name in enumerate(CLASSES)}
    timed = np.isin(cls, [CLASSES.index(c) for c in (IN_TIME, LATE, EARLY, AFTER_IMPACT)])
    lead = runs.lead_ms[:, mask][timed]
    stats: dict[str, Any] = {"count": int(lead.size)}
    for name, q in (("min", 0), ("p5", 5), ("median", 50), ("p95", 95), ("max", 100)):
        stats[name] = round(float(np.percentile(lead, q)), 4) if lead.size else None
    return {
        "cases": int(mask.sum()),
        "runs": total,
        "counts": counts,
        "rates": {name: round(n / total, 6) if total else None for name, n in counts.items()},
        "cases_in_time_at_each_phase": int((cls == 0).all(axis=0).sum()) if total else 0,
        "lead_ms": stats,
        "detections": int(runs.count[:, mask].sum()),
    }


def _other_numbers(runs: _Runs, mask: np.ndarray) -> dict[str, Any]:
    count = runs.count[:, mask]
    return {
        "cases": int(mask.sum()),
        "cases_with_detection": int((count > 0).any(axis=0).sum()) if count.size else 0,
        "runs": int(count.size),
        "runs_with_detection": int((count > 0).sum()),
        "detections": int(count.sum()),
    }


def rank(point: Mapping[str, Any]) -> tuple[Any, ...]:
    """The sort key of ``BEST_RULE``: the smallest is the best point."""
    counts = point["swings"]["counts"]
    return (
        point["others"]["cases_with_detection"],
        -counts[IN_TIME],
        counts[FALSE],
        counts[MISSED] + counts[AFTER_IMPACT],
        point["others"]["detections"],
    )


BEST_RULE = (
    "fewest cases that are not a swing and that have a detection; then the most runs of the "
    "class in_time; then the fewest runs of the class false; then the fewest runs of the "
    "classes missed and after_impact; then the fewest detections in the cases that are not a "
    "swing; then the first point of the grid (the defaults come first)"
)


def set_hash(folder: Path) -> str:
    """SHA-256 of ``set.json``. The line ends do not count (Windows writes CR LF)."""
    data = (Path(folder) / SET_FILE).read_bytes().replace(b"\r\n", b"\n")
    return hashlib.sha256(data).hexdigest()


@dataclass(frozen=True, slots=True)
class Report:
    """``data``: the object of ``report.json``. ``runs``: a row for each run at the defaults and
    at the best point of each detector (the rows of ``runs.csv``)."""

    data: dict[str, Any]
    runs: list[dict[str, Any]]


def evaluate(
    replayer: Replayer,
    bench: BenchSet,
    grid: Mapping[str, Sequence[Params]],
    phases: Sequence[int],
    *,
    lead_min_ms: float = LEAD_MIN_MS,
    lead_max_ms: float = LEAD_MAX_MS,
    group_by: GroupBy | None = None,
    jobs: int | None = None,
) -> Report:
    """Runs each detector of ``grid`` (its name and its parameter points, the defaults first) on
    the set, and gives the numbers of each point."""
    if not (math.isfinite(lead_max_ms) and 0 <= lead_min_ms <= lead_max_ms):
        raise ParameterError("the lead limits must be 0 <= minimum <= maximum")
    if not bench.cases:
        raise ParameterError("the set has no case")
    detectors = [replayer.detector(name) for name in grid]
    runs = [Run(d, p, phase) for d in detectors for p in grid[d.name] for phase in phases]
    cases = bench.cases

    def one_case(case: BenchCase) -> list[tuple[int, float, float, int]]:
        results = replayer.run(
            bench.samples(case), runs, first_us=case.first_us, blank_us=case.blank_us, fs=bench.fs
        )
        rows = []
        for r in results:
            cls, lead = -1, None
            if case.swing:
                name, lead = classify(r.first_us, case, lead_min_ms, lead_max_ms)
                cls = CLASSES.index(name)
            first = math.nan if r.first_us is None else r.first_us
            rows.append((cls, first, math.nan if lead is None else lead, r.detection_us.size))
        return rows

    # The work is in the C program: one process for each case.
    with ThreadPoolExecutor(jobs or os.cpu_count() or 1) as pool:
        table = np.array(list(pool.map(one_case, cases)), dtype=np.float64)
    # (cases, runs, 4) -> (points of all detectors, phases, cases, 4)
    table = table.transpose(1, 0, 2).reshape(-1, len(phases), len(cases), 4)

    swing = np.array([case.swing for case in cases])
    kinds = np.array([case.kind for case in cases])
    labels = np.array(group_by.labels(cases) if group_by else [""] * len(cases))
    group_names = group_by.order([c for c in cases if c.swing]) if group_by else []

    out_detectors = []
    rows: list[dict[str, Any]] = []
    at = 0
    for d in detectors:
        points = []
        arrays = []
        for params in grid[d.name]:
            t = table[at]
            at += 1
            a = _Runs(t[..., 0].astype(int), t[..., 1], t[..., 2], t[..., 3].astype(int))
            arrays.append(a)
            points.append(
                {
                    "params": params.to_json(),
                    "swings": _swing_numbers(a, swing),
                    "others": _other_numbers(a, ~swing),
                    "by_kind": {
                        kind: (_swing_numbers if kind in SWING_KINDS else _other_numbers)(
                            a, kinds == kind
                        )
                        for kind in KINDS
                        if (kinds == kind).any()
                    },
                    "groups": [
                        {"group": name, **_swing_numbers(a, swing & (labels == name))}
                        for name in group_names
                    ],
                }
            )
        best = min(range(len(points)), key=lambda k: (rank(points[k]), k))
        out_detectors.append(_detector_json(d) | {"default": 0, "best": best, "points": points})
        for where, k in (("default", 0), ("best", best)):
            rows += _run_rows(d, where, grid[d.name][k], arrays[k], cases, phases)

    data = {
        "format": FORMAT_NAME,
        "version": FORMAT_VERSION,
        "data_is_a_model": True,
        "set": {
            "name": bench.folder.resolve().name,
            "set_json_sha256": set_hash(bench.folder),
            "generator": dict(bench.generator),
            "cases": len(cases),
            "swings": int(swing.sum()),
            "others": int((~swing).sum()),
        },
        "c_source_sha256": replayer.source_hash,
        "lead_min_ms": lead_min_ms,
        "lead_max_ms": lead_max_ms,
        "block_phases": list(phases),
        "group_by": group_by.key if group_by else None,
        "best_rule": BEST_RULE,
        "detectors": out_detectors,
    }
    return Report(data, rows)


def _detector_json(d: Detector) -> dict[str, Any]:
    return {
        "name": d.name,
        "aux_name": d.aux_name,
        "extra": [{"name": x.name, "unit": x.unit, "help": x.help} for x in d.extra],
    }


def params_text(params: Mapping[str, Any]) -> str:
    """The parameters of a point of ``report.json`` as one text."""
    return Params(params["threshold"], params["blocks"], params["extra"]).text()


def _run_rows(
    d: Detector,
    where: str,
    params: Params,
    runs: _Runs,
    cases: Sequence[BenchCase],
    phases: Sequence[int],
) -> list[dict[str, Any]]:
    rows = []
    for c, case in enumerate(cases):
        for p, phase in enumerate(phases):
            first, lead = runs.first_us[p, c], runs.lead_ms[p, c]
            rows.append(
                {
                    "detector": d.name,
                    "point": where,
                    "params": params.text(),
                    "case": case.name,
                    "kind": case.kind,
                    "phase": phase,
                    "class": CLASSES[runs.cls[p, c]] if case.swing else "",
                    "first_detection_us": "" if math.isnan(first) else round(float(first), 1),
                    "lead_ms": "" if math.isnan(lead) else round(float(lead), 4),
                    "detections": int(runs.count[p, c]),
                }
            )
    return rows


# ---------------------------------------------------------------- files


def write_csv(path: Path, rows: Sequence[Mapping[str, Any]], columns: Sequence[str]) -> None:
    with Path(path).open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, columns, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def write_json(path: Path, data: Mapping[str, Any]) -> None:
    text = json.dumps(data, indent=1, allow_nan=False)
    Path(path).write_text(text + "\n", encoding="utf-8", newline="\n")


GRID_COLUMNS = (
    "detector",
    "params",
    "is_default",
    "is_best",
    *CLASSES,
    "swing_runs",
    "lead_min_ms",
    "lead_median_ms",
    "lead_max_ms",
    "other_cases",
    "other_cases_with_detection",
    "other_detections",
)
RUN_COLUMNS = (
    "detector",
    "point",
    "params",
    "case",
    "kind",
    "phase",
    "class",
    "first_detection_us",
    "lead_ms",
    "detections",
)


def grid_rows(data: Mapping[str, Any]) -> list[dict[str, Any]]:
    """One row for each parameter point of each detector (``grid.csv``)."""
    rows = []
    for d in data["detectors"]:
        for k, p in enumerate(d["points"]):
            lead = p["swings"]["lead_ms"]
            rows.append(
                {
                    "detector": d["name"],
                    "params": params_text(p["params"]),
                    "is_default": int(k == d["default"]),
                    "is_best": int(k == d["best"]),
                    **p["swings"]["counts"],
                    "swing_runs": p["swings"]["runs"],
                    "lead_min_ms": lead["min"],
                    "lead_median_ms": lead["median"],
                    "lead_max_ms": lead["max"],
                    "other_cases": p["others"]["cases"],
                    "other_cases_with_detection": p["others"]["cases_with_detection"],
                    "other_detections": p["others"]["detections"],
                }
            )
    return rows


def write_report(folder: Path, report: Report, text: str, *, with_csv: bool = False) -> list[str]:
    """Writes ``report.md`` and ``report.json`` (and ``grid.csv`` and ``runs.csv``). Gives the
    names of the files."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "report.md").write_text(text, encoding="utf-8", newline="\n")
    write_json(folder / "report.json", report.data)
    files = ["report.md", "report.json"]
    if with_csv:
        write_csv(folder / "grid.csv", grid_rows(report.data), GRID_COLUMNS)
        write_csv(folder / "runs.csv", report.runs, RUN_COLUMNS)
        files += ["grid.csv", "runs.csv"]
    return files
