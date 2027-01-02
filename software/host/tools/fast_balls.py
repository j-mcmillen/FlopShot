"""Measure the analysis of fast shots with few ball images (issue #692).

    uv run python tools/fast_balls.py WORK_FOLDER [--seed 1] [--jobs 4] [--csv FILE] [--md]
        [--every N] [--only TEXT]

It renders the shots of ``plan`` (``flopshot.synth.fast``) into WORK_FOLDER one time, runs
``analyse_record`` on each of them and compares the result with the truth. Each run with the same
folder uses the same pictures, thus two versions of the analysis can be compared. ``--seed`` gives
other shots: use one seed for the development and another one for the numbers of the document.
``--every N``: only each N-th shot. ``--only``: only the shots with this text in their name.
The report: software/docs/vision-benchmark-fast-balls.md."""

from __future__ import annotations

import argparse
import csv
import itertools
import math
import os
import pickle
import sys
import time
import zlib
from collections import Counter
from collections.abc import Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from pathlib import Path

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

import numpy as np

from flopshot.analysis import AnalysisInput, analyse_record
from flopshot.analysis.types import CAMERAS
from flopshot.storage.model import Labels
from flopshot.synth.fast import FastShot, make

SPEEDS = (40.0, 55.0, 65.0, 75.0)
PERIODS = (2000, 1500, 1000)
FIRST = (0.0, 1000.0, 2000.0)
IMAGES = (2, 3, 4)
#: The groups of the report: enclosure version 2 gives the number of the images.
IMAGE_GROUPS = tuple(range(9))
KEYS = ("ball_speed_mps", "vla_deg", "hla_deg")
#: An error above this (m/s as a part of the speed, degrees) is a wrong value, whatever its status.
WRONG = (0.03, 2.0, 3.0)
#: A launch time with a larger error (us) has the wrong flash.
LAUNCH_WRONG_US = 400.0


def plan(seed: int) -> list[FastShot]:
    """Each speed, period, first flash and number of images, with and without the club flashes. The
    club head is in each second shot. The angles and the distance are random."""
    rng = np.random.default_rng([692, seed])
    out = []
    cells = itertools.product(SPEEDS, PERIODS, FIRST, IMAGES, (True, False))
    for k, (speed, period, first, images, flashes) in enumerate(cells):
        out.append(
            FastShot(
                ball_speed_mps=speed,
                vla_deg=round(float(rng.uniform(8.0, 30.0)), 2),
                hla_deg=round(float(rng.uniform(-6.0, 6.0)), 2),
                period_us=period,
                first_us=first,
                images=images,
                distance_m=round(float(rng.uniform(0.55, 0.70)), 3),
                club=bool((k // 2 + k // 6 + k // 18 + k) % 2),
                club_flashes=flashes,
                seed=1000 * seed + k,
            )
        )
    return out


def random_plan(seed: int, count: int = 108) -> list[FastShot]:
    """Random values, not the grid of ``plan``: the first flash is not at a multiple of a step
    of the search, and it can come during the contact with the club. The periods are those that
    docs/safety.md permits."""
    rng = np.random.default_rng([6920, seed])
    return [
        FastShot(
            ball_speed_mps=round(float(rng.uniform(40.0, 75.0)), 2),
            vla_deg=round(float(rng.uniform(8.0, 30.0)), 2),
            hla_deg=round(float(rng.uniform(-6.0, 6.0)), 2),
            period_us=int(rng.choice([1500, 2000])),
            first_us=round(float(rng.uniform(0.0, 2500.0))),
            images=2 + k % 3,
            distance_m=round(float(rng.uniform(0.55, 0.70)), 3),
            club=bool(k // 3 % 2),
            club_flashes=bool(k // 6 % 2),
            seed=50_000 + 1000 * seed + k,
        )
        for k in range(count)
    ]


def on_v2(shots: list[FastShot], seed: int) -> list[FastShot]:
    """The same shots with enclosure version 2: the ball 0.64 m to 0.70 m from the unit and up to
    40 mm from its middle. Without the copies that differ only in the number of images."""
    rng = np.random.default_rng([6922, seed])
    out = {}
    for s in shots:
        key = (s.ball_speed_mps, s.period_us, s.first_us, s.club, s.club_flashes)
        along, distance = rng.uniform(-0.04, 0.04), rng.uniform(0.64, 0.70)
        new = replace(s, unit="v2", images=0, along_m=round(float(along), 3))
        out.setdefault(key, replace(new, distance_m=round(float(distance), 3)))
    return list(out.values())


def name_of(s: FastShot) -> str:
    unit = "-v2" if s.unit == "v2" else ""
    return (
        f"{s.seed:05d}{unit}-v{s.ball_speed_mps:.0f}-p{s.period_us}-f{s.first_us:.0f}-n{s.images}"
        f"{'-club' if s.club else ''}{'' if s.club_flashes else '-norest'}"
    )


def run(job: tuple[FastShot, str]) -> dict[str, object]:
    shot, work = job
    name = name_of(shot)
    file = Path(work) / f"{name}.pickle"
    if file.exists():
        made = pickle.loads(zlib.decompress(file.read_bytes()))  # written by this tool
    else:
        made = make(shot)
        part = file.with_suffix(".part")
        part.write_bytes(zlib.compress(pickle.dumps(made), 1))
        part.replace(file)
    row: dict[str, object] = {
        "name": name,
        "speed": shot.ball_speed_mps,
        "vla": shot.vla_deg,
        "hla": shot.hla_deg,
        "period_us": shot.period_us,
        "first_us": shot.first_us,
        "images": shot.images or (0 if made is None else min(made.count.values())),
        "speed_group": min(SPEEDS, key=lambda v: abs(v - shot.ball_speed_mps)),
        "first_group": min(FIRST, key=lambda v: abs(v - shot.first_us)),
        "club": shot.club,
        "club_flashes": shot.club_flashes,
    }
    if made is None:
        return {**row, "fit": "impossible"}
    start = time.perf_counter()
    result = analyse_record(
        AnalysisInput(
            record=made.record,
            record_dir=None,
            labels=Labels(),
            camera_calibration=made.cameras,
            session_calibration=made.session,
        )
    )
    row["time_s"] = round(time.perf_counter() - start, 3)
    fit = result.fit
    row |= {f"images_{c}": made.count[c] for c in CAMERAS}
    row |= {"fit": fit.status, "reason": fit.reason or "", "model": fit.model or ""}
    row["flashes"] = fit.n_positions
    row["launch_error_us"] = None if fit.launch_us is None else round(fit.launch_us - 20_000_000.0)
    true = (shot.ball_speed_mps, shot.vla_deg, shot.hla_deg)
    for key, want in zip(KEYS, true, strict=True):
        value = result.quality.values[key]
        row[f"{key}_status"] = value.status
        row[f"{key}_error"] = None if value.value is None else round(value.value - want, 4)
        row[f"{key}_sigma"] = None if value.uncertainty is None else round(value.uncertainty, 4)
    return row


def _rms(values: Sequence[float]) -> float:
    return math.sqrt(sum(v * v for v in values) / len(values)) if values else math.nan


def errors(row: dict[str, object]) -> list[float | None]:
    """The errors of the three values: the speed as a part of the true speed."""
    out: list[float | None] = []
    for key in KEYS:
        e = row.get(f"{key}_error")
        out.append(None if e is None else float(e))  # type: ignore[arg-type]
    if out[0] is not None:
        out[0] /= float(row["speed"])  # type: ignore[arg-type]
    return out


def wrong(row: dict[str, object]) -> bool:
    return any(
        e is not None and abs(e) > limit for e, limit in zip(errors(row), WRONG, strict=True)
    )


HEAD = (
    "Group",
    "Shots",
    "With a speed",
    "Speed measured / estimated",
    "VLA measured",
    "HLA measured",
    "Wrong",
    "Speed RMS / max, %",
    "VLA RMS / max, °",
    "HLA RMS / max, °",
    "Error / uncertainty RMS (speed, VLA, HLA)",
    "Time median / max, s",
)


def line(name: str, rows: Sequence[dict[str, object]]) -> list[str]:
    """One row of the table for a group of shots."""
    status = [Counter(r[f"{key}_status"] for r in rows) for key in KEYS]
    cells = [
        name,
        str(len(rows)),
        str(sum(r["ball_speed_mps_error"] is not None for r in rows)),
        f"{status[0]['measured']} / {status[0]['estimated']}",
        str(status[1]["measured"]),
        str(status[2]["measured"]),
        str(sum(wrong(r) for r in rows)),
    ]
    ratios = []
    for k, key in enumerate(KEYS):
        good = [e for r in rows if (e := errors(r)[k]) is not None]
        part = 100.0 if k == 0 else 1.0
        largest = max((abs(e) for e in good), default=math.nan)
        cells.append(f"{part * _rms(good):.2f} / {part * largest:.2f}")
        ratios.append(
            _rms(
                [
                    float(r[f"{key}_error"]) / float(r[f"{key}_sigma"])  # type: ignore[arg-type]
                    for r in rows
                    if r[f"{key}_error"] is not None
                ]
            )
        )
    cells.append(" / ".join(f"{x:.2f}" for x in ratios))
    times = [float(r["time_s"]) for r in rows]  # type: ignore[arg-type]
    cells.append(f"{np.median(times):.1f} / {max(times):.1f}")
    return cells


def groups(rows: Sequence[dict[str, object]]) -> list[tuple[str, list[dict[str, object]]]]:
    out = [("All", list(rows))]
    for title, key, values in (
        ("{} m/s", "speed_group", SPEEDS),
        ("period {} us", "period_us", PERIODS),
        ("first flash {} us", "first_group", FIRST),
        ("{} images", "images", IMAGE_GROUPS),
    ):
        for v in values:
            text = title.format(f"{v:.0f}")
            out.append((text, [r for r in rows if r[key] == v]))
    for key, yes, no in (
        ("club", "club head", "no club head"),
        ("club_flashes", "ball at rest seen", "ball at rest not seen"),
    ):
        out.append((yes, [r for r in rows if r[key]]))
        out.append((no, [r for r in rows if not r[key]]))
    for seen in (True, False):
        for n in IMAGE_GROUPS:
            text = f"{n} images, ball at rest {'seen' if seen else 'not seen'}"
            out.append((text, [r for r in rows if r["images"] == n and r["club_flashes"] == seen]))
    return [(name, g) for name, g in out if g]


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    parser.add_argument("work", type=Path)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--random", action="store_true", help="the shots of random_plan")
    parser.add_argument("--unit", choices=("v1", "v2"), default="v1")
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--every", type=int, default=1)
    parser.add_argument("--only", default="")
    parser.add_argument("--csv", type=Path)
    parser.add_argument("--md", action="store_true", help="print the table as Markdown")
    args = parser.parse_args(argv)
    args.work.mkdir(parents=True, exist_ok=True)
    shots = (random_plan if args.random else plan)(args.seed)
    if args.unit == "v2":
        shots = on_v2(shots, args.seed)
    shots = [s for s in shots if args.only in name_of(s)][:: args.every]
    with ProcessPoolExecutor(args.jobs) as pool:
        every = list(pool.map(run, [(s, str(args.work)) for s in shots]))
    rows = [r for r in every if r["fit"] != "impossible"]
    if args.csv is not None:
        names = list(dict.fromkeys(k for r in rows for k in r))
        with args.csv.open("w", newline="", encoding="utf-8") as out:
            writer = csv.DictWriter(out, names, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
    print(f"{len(rows)} shots; {len(every) - len(rows)} are not possible (no place of the unit)")
    if not rows:
        return 1
    table = [list(HEAD), *(line(name, g) for name, g in groups(rows))]
    if args.md:
        table.insert(1, ["---"] * len(HEAD))
        print("\n".join("| " + " | ".join(row) + " |" for row in table))
    else:
        widths = [max(len(row[k]) for row in table) for k in range(len(HEAD))]
        for row in table:
            print("  ".join(c.ljust(w) for c, w in zip(row, widths, strict=True)))
    good = [r for r in rows if r["fit"] == "ok" and r["launch_error_us"] is not None]
    print(f"Launch time of the results: {len(good)} known")
    for r in good:
        if abs(float(r["launch_error_us"])) > LAUNCH_WRONG_US:  # type: ignore[arg-type]
            print("LAUNCH", r["name"], r["launch_error_us"])
    print(
        "No speed:",
        dict(
            Counter(
                r["reason"] or "value not given" for r in rows if r["ball_speed_mps_error"] is None
            )
        ),
    )
    for r in rows:
        if wrong(r):
            print("WRONG", r["name"], r["model"], [r[f"{k}_status"] for k in KEYS], errors(r))
    return 0


if __name__ == "__main__":
    sys.exit(main())
