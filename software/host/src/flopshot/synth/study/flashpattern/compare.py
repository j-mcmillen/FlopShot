"""The comparison tables of the flash pattern study (the join step of the main session).

``python -m flopshot.synth.study.flashpattern.compare`` reads ``summary.csv`` and
``variants.csv`` of the folders ``reference``, ``opt1``, ``opt2``, ``opt3``, ``join`` and
``multi`` (the folders of ``OPTIONS``) for the tables 1 to 5, and ``summary.csv`` of the folder
``heldout`` (the chips set with another seed, module ``heldout``) for the table 6. It writes
``comparison.md`` next to them. It renders nothing and analyses nothing: each number is a copy
of a number of these tables, or a sum of two of them.
"""

from __future__ import annotations

import argparse
import csv
from pathlib import Path

from flopshot.synth.study.flashpattern.__main__ import OPTIONS, default_out

Row = dict[str, str]

BANDS = (
    "band_5_9",
    "band_9_13",
    "band_13_17",
    "band_17_21",
    "band_21_25",
    "band_25_29",
    "band_29_33",
)
DISTANCES = ("0.50", "0.70")
#: The folder of the chips set with another seed (module ``heldout``). It is not in ``OPTIONS``:
#: its rows are of another set and do not go into the tables 1 to 5.
HELDOUT = "heldout"
TIMINGS = ("radar", "mic", "mic-late")


def read(folder: Path, name: str, options: tuple[str, ...] = OPTIONS) -> list[Row]:
    """The rows of one table of each option, in the sequence of ``options``."""
    rows: list[Row] = []
    for option in options:
        path = folder / option / name
        if path.is_file():
            with path.open(newline="", encoding="utf-8") as fh:
                rows.extend(csv.DictReader(fh))
    return rows


def table(head: list[str], body: list[list[str]]) -> str:
    """A Markdown table. A ``|`` in a cell is escaped."""
    lines = ["| " + " | ".join(head) + " |", "| " + " | ".join("---" for _ in head) + " |"]
    for cells in body:
        lines.append("| " + " | ".join(str(c).replace("|", "\\|") for c in cells) + " |")
    return "\n".join(lines)


def find(rows: list[Row], **want: str) -> Row | None:
    """The first row with these values, or None."""
    for r in rows:
        if all(r[k] == v for k, v in want.items()):
            return r
    return None


def pair(rows: list[Row], column: str, **want: str) -> str:
    """The value of ``column`` at 0.5 m and at 0.7 m (``a / b``); ``-`` for a row that is absent."""
    out = []
    for d in DISTANCES:
        r = find(rows, distance_m=d, **want)
        out.append("-" if r is None or r[column] == "" else r[column])
    return " / ".join(out)


def percent(text: str) -> str:
    """A share (``0.3571``) as a whole percent; empty stays empty (no shot in the band)."""
    return "" if text == "" else f"{round(float(text) * 100):d}"


def keys(rows: list[Row], *columns: str) -> list[tuple[str, ...]]:
    """The different values of ``columns``, in the sequence of the rows."""
    seen: list[tuple[str, ...]] = []
    for r in rows:
        k = tuple(r[c] for c in columns)
        if k not in seen:
            seen.append(k)
    return seen


def build(folder: Path) -> str:
    """The text of ``comparison.md``."""
    summary = read(folder, "summary.csv")
    variants = read(folder, "variants.csv")
    chips = [r for r in summary if r["set"] == "chips"]
    control = [r for r in summary if r["set"] != "chips"]
    heldout = [r for r in read(folder, "summary.csv", (HELDOUT,)) if r["set"] == "chips"]
    out: list[str] = [
        "# Flash pattern study: comparison tables",
        "",
        "The command `python -m flopshot.synth.study.flashpattern.compare` makes this file from "
        "`summary.csv` and `variants.csv` of the folders `reference`, `opt1`, `opt2`, `opt3`, "
        "`join` and `multi` (tables 1 to 5), and from `summary.csv` of the folder `heldout` "
        "(table 6). Do not change it by hand. The contract (`contract.md`) gives the meaning of "
        "each column. Each pair of numbers is the value at 0.5 m and at 0.7 m.",
        "",
        "## 1. Chips (100 shots, 5 m/s to 33 m/s), the start that each row names",
        "",
        "Strict: a result from two cameras, the three errors inside the targets of Vision 4, the "
        "three values with the status `measured`. Loose: the three errors inside the targets.",
        "",
    ]
    body = []
    for variant, timing, case in keys(chips, "variant", "timing", "radar_case"):
        want = {"variant": variant, "timing": timing, "radar_case": case}
        body.append(
            [
                variant,
                timing,
                case,
                pair(chips, "strict_pass", **want),
                pair(chips, "loose_pass", **want),
                pair(chips, "slowest_pass_mps", **want),
                pair(chips, "lowest_speed_95_mps", **want),
            ]
        )
    out.append(
        table(
            [
                "Variant",
                "Start",
                "Radar case",
                "Strict pass of 100",
                "Loose pass of 100",
                "Slowest strict pass (m/s)",
                "Lowest speed, 95 % rule (m/s)",
            ],
            body,
        )
    )
    out += [
        "",
        "## 2. Chips: strict pass in each band of ball speed (percent)",
        "",
        "The bands have 15, 14, 14, 14, 14, 15 and 14 shots.",
        "",
    ]
    body = []
    for variant, timing, case in keys(chips, "variant", "timing", "radar_case"):
        for d in DISTANCES:
            r = find(chips, variant=variant, timing=timing, radar_case=case, distance_m=d)
            if r is not None:
                body.append([variant, timing, case, d, *[percent(r[b]) for b in BANDS]])
    out.append(
        table(
            [
                "Variant",
                "Start",
                "Radar case",
                "Distance (m)",
                "5-9",
                "9-13",
                "13-17",
                "17-21",
                "21-25",
                "25-29",
                "29-33",
            ],
            body,
        )
    )
    out += [
        "",
        "## 3. Full swings: the control sets of the options and the run of the join step",
        "",
        "The options: the first 10 shots of `full-wedges` and of `full-driver`. The join step "
        "(`join-today`, `join-mix8`, `join-4400x7`) and the option `multi`: the first 50 shots of "
        "three sets. Half turn: "
        "the share of the shots whose ball turns more than 180 degrees in the shortest interval.",
        "",
    ]
    body = []
    for variant, timing, case, set_name in keys(control, "variant", "timing", "radar_case", "set"):
        want = {"variant": variant, "timing": timing, "radar_case": case, "set": set_name}
        body.append(
            [
                variant,
                case,
                set_name,
                pair(control, "shots", **want),
                pair(control, "strict_pass", **want),
                pair(control, "loose_pass", **want),
                pair(control, "half_turn_share_min", **want),
            ]
        )
    out.append(
        table(
            ["Variant", "Radar case", "Set", "Shots", "Strict pass", "Loose pass", "Half turn"],
            body,
        )
    )
    out += [
        "",
        "## 4. Chips: the step of the ball and the turn of the ball between two flashes",
        "",
        "A calculation on the truth of the set (no image). Step: the movement of the ball in one "
        "interval, in ball diameters. Half turn: the share of the shots whose ball turns more "
        "than 180 degrees in the shortest interval of its pattern (min) and in one interval or "
        "more (any).",
        "",
        "The table shows the rows at 0.50 m. The rows at 0.70 m have the same values, because the "
        "calculation uses only the truth of the set. The columns of the half turn use only the "
        "intervals inside one frame: for a variant with two frames, the interval from the last "
        "flash of frame 0 to the first flash of frame 1 is not in them. The study document "
        "(section 9.1) gives a separate calculation for that interval.",
        "",
    ]
    body = []
    for variant, timing, case in keys(chips, "variant", "timing", "radar_case"):
        if timing != "radar":
            continue
        r = find(chips, variant=variant, timing=timing, radar_case=case, distance_m="0.50")
        if r is not None:
            body.append(
                [
                    variant,
                    case,
                    r["step_d_min"],
                    r["step_d_max"],
                    r["half_turn_share_min"],
                    r["half_turn_share_any"],
                ]
            )
    out.append(
        table(
            [
                "Variant",
                "Radar case",
                "Step min (D)",
                "Step max (D)",
                "Half turn, min",
                "Half turn, any",
            ],
            body,
        )
    )
    out += [
        "",
        "## 5. The patterns: flashes, exposure and the range of docs/safety.md section 2.4",
        "",
        "The row of a variant with a table contains each step and each fallback. The exposure is "
        "the minimum for the longest pattern (the rule of issue #222) and the step `2^n s` that "
        "the app sets. The ambient factor is the total exposure time against today.",
        "",
        "For a variant with a table, the exposure columns are of its longest pattern, which can be "
        "a fallback. `opt3-hybrid-p16`: 30462 us and the step -5 are of its fallback "
        "`opt2-mix8`; its two-frame step needs 12212 us for each frame (the step -6). `opt1-t3`: "
        "30462 us is of its fallback `opt2-mix8`; its longest step (5 x 7500 us) needs 30212 us, "
        "with the same step -5.",
        "",
    ]
    body = [
        [
            v["variant"],
            v["frames"],
            v["flash_count_max"],
            v["gap_min_us"],
            v["span_us"],
            v["exposure_us"],
            v["exposure_log2"],
            v["ambient_factor"],
            v["in_safety_2_4"],
        ]
        for v in variants
    ]
    out.append(
        table(
            [
                "Variant",
                "Frames",
                "Flashes (max)",
                "Shortest interval (us)",
                "First to last flash (us)",
                "Exposure min (us)",
                "Exposure step (log2 s)",
                "Ambient factor",
                "In the range of 2.4",
            ],
            body,
        )
    )
    if heldout:
        out += [
            "",
            "## 6. Chips with another seed (folder `heldout`), start `radar`",
            "",
            "The chips set made again with the seed 72102 (the set of the tables 1 to 5 has the "
            "seed 72101), with the same rules. The bands of ball speed have 14, 14, 15, 14, 14, 14 "
            "and 15 shots. The columns of the bands give the strict pass in percent.",
            "",
        ]
        body = []
        for variant, timing, case in keys(heldout, "variant", "timing", "radar_case"):
            want = {"variant": variant, "timing": timing, "radar_case": case}
            body.append(
                [
                    variant,
                    timing,
                    case,
                    pair(heldout, "strict_pass", **want),
                    pair(heldout, "loose_pass", **want),
                    pair(heldout, "slowest_pass_mps", **want),
                    " / ".join(
                        "-" if r is None else percent(r["band_5_9"])
                        for r in (find(heldout, distance_m=d, **want) for d in DISTANCES)
                    ),
                    " / ".join(
                        "-" if r is None else percent(r["band_9_13"])
                        for r in (find(heldout, distance_m=d, **want) for d in DISTANCES)
                    ),
                ]
            )
        out.append(
            table(
                [
                    "Variant",
                    "Start",
                    "Radar case",
                    "Strict pass of 100",
                    "Loose pass of 100",
                    "Slowest strict pass (m/s)",
                    "5-9 m/s (%)",
                    "9-13 m/s (%)",
                ],
                body,
            )
        )
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m flopshot.synth.study.flashpattern.compare")
    ap.add_argument("--folder", type=Path, default=None, help="the folder of the four options")
    args = ap.parse_args(argv)
    folder = args.folder or default_out("reference").parent
    (folder / "comparison.md").write_text(build(folder), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
