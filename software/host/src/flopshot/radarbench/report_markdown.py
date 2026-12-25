"""The Markdown text of a report of the radar bench, from the object of ``report.json``."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

from flopshot.radarbench.format import SWING_KINDS
from flopshot.radarbench.report import CLASSES, params_text, rank

#: The largest number of grid points in the table of the text. ``report.json`` has all of them.
GRID_ROWS_MAX = 20

_MEANING = {
    "in_time": "The first detection is {lo:g} ms to {hi:g} ms before the impact.",
    "late": "The first detection is before the impact, but less than {lo:g} ms: too late for the "
    "flash sequence.",
    "early": "The first detection is in the downswing, more than {hi:g} ms before the impact.",
    "false": "The first detection is before the start of the downswing: a movement before the "
    "swing started the shot.",
    "after_impact": "The first detection is at the impact or after it.",
    "missed": "The run has no detection.",
}


def _cell(value: Any) -> str:
    return str(value).replace("|", "\\|").replace("\n", " ")


def _table(head: Sequence[str], rows: Sequence[Sequence[Any]]) -> list[str]:
    lines = ["| " + " | ".join(head) + " |", "|" + " --- |" * len(head)]
    lines += ["| " + " | ".join(_cell(c) for c in row) + " |" for row in rows]
    return [*lines, ""]


def _rate(numbers: Mapping[str, Any], name: str) -> str:
    rate = numbers["rates"][name]
    return "-" if rate is None else f"{100 * rate:.1f} % ({numbers['counts'][name]})"


def _ms(value: float | None) -> str:
    return "-" if value is None else f"{value:.2f}"


def _swing_cells(n: Mapping[str, Any]) -> list[str]:
    return [_rate(n, name) for name in CLASSES]


def _lead_cells(n: Mapping[str, Any]) -> list[str]:
    lead = n["lead_ms"]
    return [str(lead["count"]), *(_ms(lead[k]) for k in ("min", "p5", "median", "p95", "max"))]


def _other_cell(n: Mapping[str, Any]) -> str:
    return f"{n['cases_with_detection']} of {n['cases']}" if n["cases"] else "-"


LEAD_HEAD = ("Runs with a lead", "Minimum", "5 %", "Median", "95 %", "Maximum")


def markdown(data: Mapping[str, Any]) -> str:
    """The report as Markdown."""
    names = [d["name"] for d in data["detectors"]]
    lo, hi = data["lead_min_ms"], data["lead_max_ms"]
    title = (
        f"# Report of the radar club detector {names[0]}"
        if len(names) == 1
        else "# Comparison of the radar club detectors " + ", ".join(names)
    )
    info = data["set"]
    phases = data["block_phases"]
    out = [
        title,
        "",
        "**The data of the set is a model. It is not a measurement of a real swing. A result of "
        "this report does not prove that a detector operates on the board.**",
        "",
        "## The set",
        "",
        f"- Name: `{info['name']}`",
        f"- SHA-256 of `set.json`: `{info['set_json_sha256']}`. It does not include the sample "
        "files.",
        f"- Cases: {info['cases']} ({info['swings']} swings, {info['others']} that are not a "
        "swing)",
        f"- SHA-256 of the C sources of the detectors: `{data['c_source_sha256']}`",
        "- Generator:",
        "",
        "```json",
        json.dumps(info["generator"], indent=1),
        "```",
        "",
        "## The method",
        "",
        f"Each detector runs on each case with {len(phases)} block phases (frames: "
        f"{', '.join(str(p) for p in phases)}). The block phase is the start of the first block "
        "in the data. On the board it is random. One case at one block phase is one run.",
        "",
        "The time of a detection is the end of the block that completes it. Only the first "
        "detection of a swing counts: in the firmware one detection disarms the detector. The "
        "lead is the time from the first detection to the impact. Each run of a swing has one "
        "class:",
        "",
        *_table(
            ("Class", "Meaning"),
            [(f"`{c}`", _MEANING[c].format(lo=lo, hi=hi)) for c in CLASSES],
        ),
        f"**The limits {lo:g} ms and {hi:g} ms are parameters of the report. The first values "
        "are 4 ms and 12 ms. They are a decision of the owner.** The minimum is the time that "
        "the default flash pattern needs before the impact (approximately 3.5 ms, plus "
        "`flash_delay_us`). The maximum is approximately the length of the default flash "
        "sequence (7 x 1750 us).",
        "",
        "A case that is not a swing must have no detection. The target of `docs/critical-path.md` "
        "is: no detection in 20 of 20 movements that are not a swing. The kind `noise` is not a "
        "movement. A case counts if it has a detection at one block phase or more.",
        "",
        f"The rule for the best point: {data['best_rule']}. **The best point comes from the same "
        "set as its numbers. Thus these numbers are optimistic. Use a second set (another seed) "
        "to examine a point.**",
        "",
        "## Summary",
        "",
    ]
    rows = []
    for d in data["detectors"]:
        for title, k in (("defaults", d["default"]), ("best point", d["best"])):
            p = d["points"][k]
            rows.append(
                [d["name"], title, params_text(p["params"]), *_swing_cells(p["swings"])]
                + [_other_cell(p["others"]), p["others"]["detections"]]
            )
    out += _table(
        ("Detector", "Point", "Parameters", *CLASSES)
        + ("Other cases with a detection", "Detections in them"),
        rows,
    )
    if not info["swings"]:
        out += ["The set has no swing: the rates of the classes have no value.", ""]
    if not info["others"]:
        out += [
            "**The set has only swings: the report does not show if a movement that is not a "
            "swing gives a detection, and the rule for the best point has no first step.**",
            "",
        ]
    for d in data["detectors"]:
        out += _detector(d, data)
    return "\n".join(out).rstrip("\n") + "\n"


def _detector(d: Mapping[str, Any], data: Mapping[str, Any]) -> list[str]:
    out = [f"## Detector {d['name']}", ""]
    if d["default"] == d["best"]:
        shown = [("defaults, also the best point", d["default"])]
    else:
        shown = [("defaults", d["default"]), ("best point", d["best"])]
    for title, k in shown:
        p = d["points"][k]
        swings = p["swings"]
        out += [f"### {d['name']}: {title}", "", f"Parameters: {params_text(p['params'])}.", ""]
        if swings["cases"]:
            out += [
                f"{swings['cases_in_time_at_each_phase']} of {swings['cases']} swings are "
                "`in_time` at each block phase. The number of all detections in the swings is "
                f"{swings['detections']}. The lead (ms) of the runs of the classes `in_time`, "
                "`late`, `early` and `after_impact` (a negative lead is after the impact):",
                "",
            ]
            rows = [["all swings", *_swing_cells(swings), *_lead_cells(swings)]]
            for kind, n in p["by_kind"].items():
                if kind in SWING_KINDS:
                    rows.append([f"kind `{kind}`", *_swing_cells(n), *_lead_cells(n)])
            for g in p["groups"]:
                label = f"`{data['group_by']}`: {g['group']}"
                rows.append([label, *_swing_cells(g), *_lead_cells(g)])
            out += _table(("Swings", *CLASSES, *LEAD_HEAD), rows)
        rows = [
            [f"`{kind}`", n["cases"], n["cases_with_detection"], n["detections"]]
            for kind, n in p["by_kind"].items()
            if kind not in SWING_KINDS
        ]
        if rows:
            out += _table(
                ("Cases that are not a swing", "Cases", "With a detection", "All detections"),
                rows,
            )
    order = sorted(range(len(d["points"])), key=lambda k: (rank(d["points"][k]), k))
    out += [f"### {d['name']}: the grid", ""]
    if len(order) > GRID_ROWS_MAX:
        out += [
            f"The best {GRID_ROWS_MAX} of {len(order)} points, in the sequence of the rule. The "
            "file `report.json` has all points.",
            "",
        ]
    rows = []
    for k in order[:GRID_ROWS_MAX]:
        p = d["points"][k]
        mark = " (defaults)" if k == d["default"] else ""
        rows.append(
            [params_text(p["params"]) + mark, *_swing_cells(p["swings"])]
            + [_ms(p["swings"]["lead_ms"]["median"]), _other_cell(p["others"])]
        )
    out += _table(
        ("Parameters", *CLASSES, "Median lead (ms)", "Other cases with a detection"), rows
    )
    return out
