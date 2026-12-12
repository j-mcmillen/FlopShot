"""The command ``flopshot-benchmark-v4``: the benchmark of Vision 4 (task V4-T7, issue #89;
vision-design.md section 12.5.2).

    flopshot-benchmark-v4 run --work <folder> --data <folder> [--doc <file>]
                              [--part ci|full] [--profile study,study-7] [--distance 0.5,0.7]
                              [--count N] [--jobs N] [--check]
    flopshot-benchmark-v4 report --data <folder> --doc <file>
    flopshot-benchmark-v4 check --data <folder> --part ci|full

``run`` makes the sessions of the sets of the part (``flopshot.synth.sets``, full size) in the
work folder, runs the benchmark on each session (``flopshot.benchmark.runner``, the analysis
of ``flopshot.analysis``, no result files), and writes the data tables (``shots.csv``,
``cells.csv``, ``run.json``) into the data folder and, with ``--doc``, the Markdown report. A
session that the index of the work folder (``sets.json``) has is not made again. ``report``
makes the Markdown report again from the data tables. ``check`` is the check of the targets
(``vision4.check``).

Exit status: 0; 1 when the check fails or a file cannot be written; 2 for a bad argument.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
import time
from collections.abc import Sequence
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from flopshot.benchmark import vision4
from flopshot.benchmark.interface import resolve_analysis
from flopshot.benchmark.runner import BenchmarkError, run_benchmark

RUN_JSON = "run.json"
SHOTS_CSV = "shots.csv"


def _floats(text: str) -> list[float]:
    try:
        return [float(p) for p in text.split(",") if p.strip()]
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"not a list of numbers: {text}") from exc


def _names(text: str) -> list[str]:
    return [p.strip() for p in text.split(",") if p.strip()]


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="flopshot-benchmark-v4",
        description="The benchmark of Vision 4: ball speed and launch angles of the synthetic "
        "full swings against the targets, with the error report.",
    )
    sub = p.add_subparsers(dest="command", required=True)
    r = sub.add_parser("run", help="make the sessions, run the benchmark, write the tables")
    r.add_argument("--work", type=Path, required=True, help="the folder of the sessions")
    r.add_argument("--data", type=Path, required=True, help="the folder of the data tables")
    r.add_argument("--doc", type=Path, default=None, help="write the Markdown report here")
    r.add_argument("--part", choices=list(vision4.PARTS), default="ci", help="(ci)")
    r.add_argument("--profile", type=_names, default=list(vision4.PROFILES), help="(study,study-7)")
    r.add_argument(
        "--distance", type=_floats, default=list(vision4.DISTANCES_M), help="m (0.5,0.7)"
    )
    r.add_argument("--set", dest="sets", type=_names, default=None, help="(the sets of the part)")
    r.add_argument("--count", type=int, default=None, help="shots of each set (the part)")
    r.add_argument(
        "--size",
        choices=("full", "ci"),
        default="full",
        help="the image size of the sets; ci (320 x 200) is only for the tests of the command, "
        "the targets are for the full size (full)",
    )
    r.add_argument("--jobs", type=int, default=1, help="processes (1)")
    r.add_argument("--check", action="store_true", help="do the check of the targets")
    rep = sub.add_parser("report", help="make the Markdown report from the data tables")
    rep.add_argument("--data", type=Path, required=True)
    rep.add_argument("--doc", type=Path, required=True)
    c = sub.add_parser("check", help="the check of the targets on the data tables")
    c.add_argument("--data", type=Path, required=True)
    c.add_argument("--part", choices=list(vision4.PARTS), default=None, help="(of run.json)")
    return p


# ---------------------------------------------------------------- one session (a process)


def _job(
    work: str, set_name: str, profile: str, distance: float, count: int | None, size: str
) -> tuple[Any, dict[str, Any]]:
    """The job of the set (each set of the part has one session) and the index of ``work``."""
    from flopshot.synth.sets.build import INDEX_FILE, jobs
    from flopshot.synth.sets.manifest import read_json

    (job,) = jobs(sets=[set_name], profiles=[profile], distances=[distance], size=size, count=count)
    path = Path(work) / INDEX_FILE
    index = (read_json(path).get("sessions") or {}) if path.is_file() else {}
    return job, index


def one_session(
    work: str, set_name: str, profile: str, distance: float, count: int | None, size: str
) -> dict[str, Any]:
    """Make (or find) the session of one set, profile and distance, and run the benchmark on
    it. Runs in a process of the pool: it returns only plain data."""
    from flopshot.synth.sets.build import write_job
    from flopshot.synth.sets.manifest import index_entry

    job, index = _job(work, set_name, profile, distance, count, size)
    out = Path(work)
    old = index.get(job.key)
    entry = None
    render_s = 0.0
    if old is not None and (out / str(old.get("folder", ""))).is_dir():
        folder = out / str(old["folder"])
    else:
        root = job.folder(out)
        if root.is_dir():
            # A session of a stopped run: not in the index, made again.
            shutil.rmtree(root)
        t0 = time.perf_counter()
        session = write_job(job, out)
        render_s = time.perf_counter() - t0
        folder = session.folder
        entry = index_entry(job, out, folder, render_s)
    t0 = time.perf_counter()
    run = run_benchmark([folder], resolve_analysis("auto"), write_results=False)
    analysis_s = time.perf_counter() - t0
    shots = [
        vision4.shot_of(o, run.rows, profile=profile, set_name=set_name, seed=job.seed)
        for o in run.outcomes
    ]
    return {
        "key": job.key,
        "entry": entry,
        "set": set_name,
        "set_seed": _set_seed(set_name),
        "session_seed": job.seed,
        "shots": shots,
        "versions": [
            {
                "analysis_version": k[0],
                "settings_version": k[1],
                "detector": k[2],
                "detector_version": k[3],
                "shots": n,
            }
            for k, n in run.versions.items()
        ],
        "render_s": render_s,
        "analysis_s": analysis_s,
    }


def _set_seed(name: str) -> int:
    from flopshot.synth.sets.plan import SETS

    return SETS[name].seed


# ---------------------------------------------------------------- the run


def commit_text() -> str:
    """The commit of the code: ``GITHUB_SHA`` in a workflow, else ``git rev-parse HEAD`` of the
    folder of this file, with "+changes" when the working tree has changes."""
    sha = os.environ.get("GITHUB_SHA")
    if sha:
        return sha
    here = Path(__file__).resolve().parent
    try:
        head = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=here, capture_output=True, text=True, check=True
        ).stdout.strip()
        dirty = subprocess.run(
            ["git", "status", "--porcelain", "--", "."],
            cwd=here.parents[2],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"
    return head + (" +changes" if dirty else "")


def _merge_versions(results: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    total: dict[tuple[str, ...], int] = {}
    for r in results:
        for v in r["versions"]:
            k = tuple(
                v[n]
                for n in ("analysis_version", "settings_version", "detector", "detector_version")
            )
            total[k] = total.get(k, 0) + int(v["shots"])
    return [
        {
            "analysis_version": k[0],
            "settings_version": k[1],
            "detector": k[2],
            "detector_version": k[3],
            "shots": n,
        }
        for k, n in sorted(total.items())
    ]


def do_run(args: argparse.Namespace) -> int:
    from flopshot.synth.sets.build import INDEX_FILE
    from flopshot.synth.sets.manifest import add_to_index
    from flopshot.synth.sets.plan import SCALES, SETS
    from flopshot.synth.sets.profiles import PROFILES

    part = vision4.PARTS[args.part]
    sets = args.sets or list(part.sets)
    count = args.count if args.count is not None else part.count
    bad = [s for s in sets if s not in SETS] + [p for p in args.profile if p not in PROFILES]
    if bad or args.jobs < 1 or (count is not None and count < 1):
        print(
            f"flopshot-benchmark-v4: bad arguments: {', '.join(bad) or 'count or jobs'}",
            file=sys.stderr,
        )
        return 2
    work: Path = args.work
    work.mkdir(parents=True, exist_ok=True)
    todo = [(s, p, d) for p in args.profile for s in sets for d in args.distance]
    t_all = time.perf_counter()
    results: list[dict[str, Any]] = []

    def done(r: dict[str, Any]) -> None:
        if r["entry"] is not None:
            add_to_index(work, r["key"], r["entry"])
        results.append(r)
        n = len(r["shots"])
        a = sum(1 for s in r["shots"] if s.all_a)
        b = sum(1 for s in r["shots"] if s.all_b)
        print(
            f"{r['key']}: {n} shots, (a) {a}, (b) {b}; render {r['render_s']:.0f} s, "
            f"analysis {r['analysis_s']:.0f} s",
            flush=True,
        )

    try:
        if args.jobs == 1:
            for s, p, d in todo:
                done(one_session(str(work), s, p, d, count, args.size))
        else:
            with ProcessPoolExecutor(max_workers=args.jobs) as pool:
                futures = [
                    pool.submit(one_session, str(work), s, p, d, count, args.size)
                    for s, p, d in todo
                ]
                for f in as_completed(futures):
                    done(f.result())
    except (BenchmarkError, OSError, ValueError) as exc:
        print(f"flopshot-benchmark-v4: {exc}", file=sys.stderr)
        return 1
    wall = time.perf_counter() - t_all
    shots = sorted((s for r in results for s in r["shots"]), key=vision4.sort_key)
    scale = SCALES[args.size]
    meta = {
        "part": part.name,
        "created_utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "commit": commit_text(),
        "versions": _merge_versions(results),
        "profiles": list(args.profile),
        "distances_m": list(args.distance),
        "count": count,
        "image_size": f"{round(1280 * scale)} x {round(800 * scale)}",
        "sets": {
            name: {
                "seed": _set_seed(name),
                "session_seeds": sorted({r["session_seed"] for r in results if r["set"] == name}),
            }
            for name in sets
        },
        "jobs": args.jobs,
        "time_s": {
            "wall": round(wall, 1),
            "render": round(sum(r["render_s"] for r in results), 1),
            "analysis": round(sum(r["analysis_s"] for r in results), 1),
        },
        "platform": f"{platform.system()} {platform.machine()}, Python {platform.python_version()}",
        "command": "flopshot-benchmark-v4 run --part "
        + part.name
        + (f" --count {args.count}" if args.count is not None else "")
        + (f" --set {','.join(args.sets)}" if args.sets else "")
        + f" --profile {','.join(args.profile)} --distance "
        + ",".join(f"{d:g}" for d in args.distance)
        + f" --jobs {args.jobs}",
    }
    try:
        vision4.write_data(args.data, shots)
        (args.data / RUN_JSON).write_text(
            json.dumps(meta, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n"
        )
        if args.doc is not None:
            _write_doc(args.data, args.doc, shots, meta)
    except OSError as exc:
        print(f"flopshot-benchmark-v4: a file cannot be written: {exc}", file=sys.stderr)
        return 1
    print(f"{len(shots)} shots in {wall:.0f} s. Data: {args.data}. Index: {work / INDEX_FILE}")
    if args.check:
        return _print_check(shots, part.name)
    return 0


def _write_doc(data: Path, doc: Path, shots: Sequence[vision4.Shot], meta: dict) -> None:
    rel = os.path.relpath(data.resolve(), doc.resolve().parent).replace(os.sep, "/")
    doc.parent.mkdir(parents=True, exist_ok=True)
    doc.write_text(vision4.markdown(shots, meta, data_folder=rel), encoding="utf-8", newline="\n")


def _print_check(shots: Sequence[vision4.Shot], part: str) -> int:
    lines = vision4.check(shots, part)
    for line in lines:
        print(f"{'PASS' if line.ok else 'FAIL'} rule {line.rule}: {line.text}")
    ok = all(line.ok for line in lines)
    print(f"Check of the targets ({part}): {'pass' if ok else 'fail'}")
    return 0 if ok else 1


def _read(data: Path) -> tuple[list[vision4.Shot], dict[str, Any]]:
    shots = vision4.read_shots_csv((data / SHOTS_CSV).read_text(encoding="utf-8"))
    meta = json.loads((data / RUN_JSON).read_text(encoding="utf-8"))
    return shots, meta


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "run":
        return do_run(args)
    try:
        shots, meta = _read(args.data)
    except (OSError, ValueError, KeyError) as exc:
        print(f"flopshot-benchmark-v4: cannot read the data tables: {exc}", file=sys.stderr)
        return 1
    if args.command == "report":
        try:
            _write_doc(args.data, args.doc, shots, meta)
        except OSError as exc:
            print(f"flopshot-benchmark-v4: a file cannot be written: {exc}", file=sys.stderr)
            return 1
        print(f"Report: {args.doc}")
        return 0
    return _print_check(shots, args.part or meta.get("part", "full"))


if __name__ == "__main__":
    raise SystemExit(main())
