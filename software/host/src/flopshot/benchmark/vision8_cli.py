"""The command ``flopshot-benchmark-v8``: the benchmark of Vision 8, the measured spin of a
marked ball (task V8-T4, issue #105; ``flopshot.benchmark.vision8``).

    flopshot-benchmark-v8 run --work <folder> --data <folder> [--doc <file>]
                              [--part ci|full|profiles] [--profile P,...]
                              [--distance 0.5,0.7]
                              [--count N] [--jobs N] [--load TEXT] [--note TEXT] [--check]
    flopshot-benchmark-v8 report --data <folder> --doc <file>
    flopshot-benchmark-v8 check --data <folder> [--part ci|full|profiles]

``run`` makes the sessions of the spin sets of the part (``flopshot.synth.sets.plan``,
``SPIN_SETS``, full size) in the work folder, analyses each record (the time of each shot) and
compares the spin and the orientation of each image with the truth, writes the data tables
(``shots.csv``, ``images.csv``, ``cells.csv``, ``run.json``) after each session and, with
``--doc``, the Markdown report. A session that the index of the work folder has with the same
size, count and spec hash is not made again (as ``flopshot-benchmark-v4``). ``report`` makes
``cells.csv`` and the report again from the data tables. ``check`` is ``vision8.check``.

``--profile``: the profiles of the run; the default is the profiles of the part (``measured``
for the parts ``ci`` and ``full``, ``vision8.ALL_PROFILES`` for the part ``profiles``, issue
#310). The data of a run with each profile has the rows of each profile; the check (rules 1 to
4) uses the profile ``measured`` only.

Exit status: 0; 1 when the check fails or a file cannot be written; 2 for a bad argument.
"""

from __future__ import annotations

import argparse
import os
import platform
import shutil
import sys
import time
from collections.abc import Sequence
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from flopshot.benchmark import vision8
from flopshot.benchmark.vision4_cli import _floats, _names, commit_text, session_base, usable_entry


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="flopshot-benchmark-v8",
        description="The benchmark of Vision 8: the measured spin of synthetic marked balls "
        "against the targets, with the error report.",
    )
    sub = p.add_subparsers(dest="command", required=True)
    r = sub.add_parser("run", help="make the sessions, run the benchmark, write the tables")
    r.add_argument("--work", type=Path, required=True, help="the folder of the sessions")
    r.add_argument("--data", type=Path, required=True, help="the folder of the data tables")
    r.add_argument("--doc", type=Path, default=None, help="write the Markdown report here")
    r.add_argument("--part", choices=list(vision8.PARTS), default="ci", help="(ci)")
    r.add_argument("--profile", type=_names, default=None, help="(the profiles of the part)")
    r.add_argument(
        "--distance", type=_floats, default=list(vision8.DISTANCES_M), help="m (0.5,0.7)"
    )
    r.add_argument("--set", dest="sets", type=_names, default=None, help="(the sets of the part)")
    r.add_argument("--count", type=int, default=None, help="shots of each set (the part)")
    r.add_argument("--jobs", type=int, default=1, help="processes (1)")
    r.add_argument(
        "--load",
        default="",
        help='a text for the row "Load" of the report: the other work of the computer during '
        "the run (the time of a shot depends on it)",
    )
    r.add_argument("--note", default="", help='a text for the row "Note" of the report')
    r.add_argument("--check", action="store_true", help="do the check of the targets")
    rep = sub.add_parser("report", help="make cells.csv and the report from the data tables")
    rep.add_argument("--data", type=Path, required=True)
    rep.add_argument("--doc", type=Path, required=True)
    c = sub.add_parser("check", help="the check of the targets on the data tables")
    c.add_argument("--data", type=Path, required=True)
    c.add_argument("--part", choices=list(vision8.PARTS), default=None, help="(of run.json)")
    return p


def _job(set_name: str, profile: str, distance: float, count: int | None) -> Any:
    from flopshot.synth.sets.build import jobs

    (job,) = jobs(
        sets=[set_name], profiles=[profile], distances=[distance], size="full", count=count
    )
    return job


def one_session(
    work: str,
    set_name: str,
    profile: str,
    distance: float,
    count: int | None,
    old: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Make (or use again) the session of one set, profile and distance, and analyse it. Runs
    in a process of the pool: it returns only plain data; it does not read or write the index
    (only the main process does)."""
    from flopshot.synth.sets.build import write_job
    from flopshot.synth.sets.manifest import index_entry

    job = _job(set_name, profile, distance, count)
    out = Path(work)
    entry = None
    render_s = 0.0
    if old is not None:
        folder = out / str(old["folder"])
        made_s = old.get("seconds")
    else:
        base = session_base(out, job)
        root = job.folder(base)
        if root.is_dir():
            shutil.rmtree(root)
        t0 = time.perf_counter()
        session = write_job(job, base)
        render_s = time.perf_counter() - t0
        made_s = render_s
        folder = session.folder
        entry = index_entry(job, out, folder, render_s)
    first_before = vision8.first_shot
    t0 = time.perf_counter()
    shots, images = vision8.analyse_session(
        Path(folder),
        set_name=set_name,
        profile=profile,
        distance_m=distance,
        session_seed=job.seed,
    )
    analysis_s = time.perf_counter() - t0
    from flopshot.analysis.pipeline import ANALYSIS_VERSION

    return {
        "key": job.key,
        "entry": entry,
        "set": set_name,
        "session_seed": job.seed,
        "shots": [asdict(s) for s in shots],
        "images": [asdict(i) for i in images],
        "analysis_version": ANALYSIS_VERSION,
        "render_s": render_s,
        "made_s": None if made_s is None else float(made_s),
        "analysis_s": analysis_s,
        # The first shot of this process, when it is in this session (issue #306).
        "first_shot": vision8.first_shot if vision8.first_shot is not first_before else None,
    }


def _set_seed(name: str) -> int:
    from flopshot.synth.sets.plan import set_def

    return set_def(name).seed


def do_run(args: argparse.Namespace) -> int:
    from flopshot.synth.sets.build import INDEX_FILE
    from flopshot.synth.sets.manifest import add_to_index, read_json
    from flopshot.synth.sets.plan import SPIN_SETS
    from flopshot.synth.sets.profiles import PROFILES

    part = vision8.PARTS[args.part]
    if args.profile is None:
        args.profile = list(part.profiles)
    sets = args.sets or list(part.sets)
    count = args.count if args.count is not None else part.count
    bad = [s for s in sets if s not in SPIN_SETS] + [p for p in args.profile if p not in PROFILES]
    if bad or args.jobs < 1 or (count is not None and count < 1):
        print(
            f"flopshot-benchmark-v8: bad arguments: {', '.join(bad) or 'count or jobs'}",
            file=sys.stderr,
        )
        return 2
    work: Path = args.work
    work.mkdir(parents=True, exist_ok=True)
    todo = [(s, p, d) for p in args.profile for s in sets for d in args.distance]
    try:
        index = read_json(work / INDEX_FILE).get("sessions") or {}
        olds = []
        for s, p, d in todo:
            job = _job(s, p, d, count)
            olds.append(usable_entry(work, job, index.get(job.key)))
    except (OSError, ValueError) as exc:
        print(f"flopshot-benchmark-v8: {exc}", file=sys.stderr)
        return 1
    t_all = time.perf_counter()
    results: list[dict[str, Any]] = []

    def meta_of(complete: bool, n_shots: int) -> dict[str, Any]:
        made = [r["made_s"] for r in results]
        versions = sorted({r["analysis_version"] for r in results})
        return {
            "part": part.name,
            "created_utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "commit": commit_text(),
            "analysis_versions": versions,
            "profiles": list(args.profile),
            "distances_m": list(args.distance),
            "count": count,
            "image_size": "1280 x 800",
            "shots": n_shots,
            "sets": {
                name: {
                    "seed": _set_seed(name),
                    "session_seeds": sorted(
                        {r["session_seed"] for r in results if r["set"] == name}
                    ),
                }
                for name in sets
            },
            "jobs": args.jobs,
            "complete": complete,
            "sessions_done": len(results),
            "sessions_total": len(todo),
            "time_s": {
                "wall": round(time.perf_counter() - t_all, 1),
                "render": None if any(m is None for m in made) else round(sum(made), 1),
                "render_in_run": round(sum(r["render_s"] for r in results), 1),
                "analysis": round(sum(r["analysis_s"] for r in results), 1),
            },
            "first_shots": [r["first_shot"] for r in results if r.get("first_shot")],
            "platform": (
                f"{platform.system()} {platform.machine()}, Python {platform.python_version()}"
            ),
            "command": "flopshot-benchmark-v8 run --part "
            + part.name
            + (f" --count {args.count}" if args.count is not None else "")
            + (f" --set {','.join(args.sets)}" if args.sets else "")
            + f" --profile {','.join(args.profile)} --distance "
            + ",".join(f"{d:g}" for d in args.distance)
            + f" --jobs {args.jobs}",
            "load": " ".join(str(args.load).split()),
            "note": " ".join(str(args.note).split()),
        }

    def tables(complete: bool) -> tuple[list[vision8.Shot], list[vision8.Image], dict[str, Any]]:
        shots = [vision8.Shot(**s) for r in results for s in r["shots"]]
        images = [vision8.Image(**i) for r in results for i in r["images"]]
        meta = meta_of(complete, len(shots))
        vision8.write_data(args.data, shots, images, meta)
        return shots, images, meta

    def done(r: dict[str, Any]) -> None:
        if r["entry"] is not None:
            add_to_index(work, r["key"], r["entry"])
        results.append(r)
        tables(False)
        sh = [vision8.Shot(**s) for s in r["shots"]]
        print(
            f"{r['key']}: {len(sh)} shots, measured spin {sum(s.measured_spin for s in sh)}, "
            f"status measured {sum(s.status_measured for s in sh)}, "
            f"(a) {sum(s.inside_a for s in sh)}; render {r['render_s']:.0f} s, analysis "
            f"{r['analysis_s']:.0f} s ({len(results)} of {len(todo)})",
            flush=True,
        )

    try:
        if args.jobs == 1:
            for (s, p, d), old in zip(todo, olds, strict=True):
                done(one_session(str(work), s, p, d, count, old))
        else:
            with ProcessPoolExecutor(max_workers=args.jobs) as pool:
                futures = [
                    pool.submit(one_session, str(work), s, p, d, count, old)
                    for (s, p, d), old in zip(todo, olds, strict=True)
                ]
                for f in as_completed(futures):
                    done(f.result())
    except (OSError, ValueError) as exc:
        print(f"flopshot-benchmark-v8: {exc}", file=sys.stderr)
        return 1
    try:
        shots, images, meta = tables(True)
        if args.doc is not None:
            _write_doc(args.data, args.doc, shots, images, meta)
    except OSError as exc:
        print(f"flopshot-benchmark-v8: a file cannot be written: {exc}", file=sys.stderr)
        return 1
    print(f"{len(shots)} shots in {meta['time_s']['wall']:.0f} s. Data: {args.data}.")
    if args.check:
        return _print_check(shots, images, part.name, complete=meta["complete"] is True)
    return 0


def _write_doc(
    data: Path,
    doc: Path,
    shots: Sequence[vision8.Shot],
    images: Sequence[vision8.Image],
    meta: dict[str, Any],
) -> None:
    rel = os.path.relpath(Path(data).resolve(), Path(doc).resolve().parent).replace(os.sep, "/")
    notes_file = Path(data) / vision8.NOTES_FILE
    notes = notes_file.read_text(encoding="utf-8") if notes_file.is_file() else ""
    doc.parent.mkdir(parents=True, exist_ok=True)
    doc.write_text(
        vision8.markdown(shots, images, meta, data_folder=rel, notes=notes),
        encoding="utf-8",
        newline="\n",
    )


def _print_check(
    shots: Sequence[vision8.Shot],
    images: Sequence[vision8.Image],
    part: str,
    *,
    complete: bool,
) -> int:
    lines = vision8.check(shots, images, part, complete=complete)
    for line in lines:
        print(f"{'PASS' if line.ok else 'FAIL'} rule {line.rule}: {line.text}")
    ok = all(line.ok for line in lines)
    print(f"Check of the targets ({part}): {'pass' if ok else 'fail'}")
    return 0 if ok else 1


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "run":
        return do_run(args)
    try:
        shots, images, meta = vision8.read_data(args.data)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"flopshot-benchmark-v8: cannot read the data tables: {exc}", file=sys.stderr)
        return 1
    if args.command == "report":
        try:
            vision8.write_data(args.data, shots, images, meta)
            _write_doc(args.data, args.doc, shots, images, meta)
        except OSError as exc:
            print(f"flopshot-benchmark-v8: a file cannot be written: {exc}", file=sys.stderr)
            return 1
        print(f"Report: {args.doc}")
        return 0
    part = args.part or meta.get("part", "full")
    if part not in vision8.PARTS:
        print(f"flopshot-benchmark-v8: unknown part {part!r} in run.json", file=sys.stderr)
        return 1
    return _print_check(shots, images, part, complete=meta.get("complete") is True)


if __name__ == "__main__":
    raise SystemExit(main())
