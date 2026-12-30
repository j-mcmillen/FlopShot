"""The command ``flopshot-benchmark-v4``: the benchmark of Vision 4 (task V4-T7, issue #89;
vision-design.md section 12.5.2).

    flopshot-benchmark-v4 run --work <folder> --data <folder> [--doc <file>]
                              [--part ci|full] [--profile <names>] [--any-profile]
                              [--distance 0.5,0.7] [--count N] [--jobs N] [--check]
    flopshot-benchmark-v4 report --data <folder> --doc <file>
    flopshot-benchmark-v4 check --data <folder> --part ci|full
    flopshot-benchmark-v4 compare --baseline <folder> --data <folder> [--doc <file>]
                                  [--json <file>] [--complete]

``run`` makes the sessions of the sets of the part (``flopshot.synth.sets``, full size) in the
work folder, runs the benchmark on each session (``flopshot.benchmark.runner``, the analysis
of ``flopshot.analysis``, no result files), and writes the data tables (``shots.csv``,
``cells.csv``, ``run.json``) into the data folder after each session and, with ``--doc``, the
Markdown report at the end. Each set has its profiles (``vision4.profiles_of``). ``--profile``
limits them: a set with no profile left is not run. With ``--any-profile``, each set is run with
the profiles of ``--profile``, also with a profile that the plan does not use for the set (a
measurement by hand, not a part). A session that the index of the work folder (``sets.json``) has
with the same size, count and spec hash is not made again. Each session has its own folder
``<work>/<size>-<count>-<spec hash>/``: a session of another count or spec is not deleted. Only
the main process reads and writes the index. ``report`` makes ``cells.csv`` and the Markdown
report again from ``shots.csv`` and ``run.json``. ``check`` is the check of the targets
(``vision4.check``). ``compare`` compares the data tables of a run with those of a baseline and
finds a regression (``flopshot.benchmark.vision4_compare``; issue #416).

An error or Ctrl+C stops ``run`` at once: no other session starts, and the sessions that finished
are in the index and in the tables. The same command continues the run
(``flopshot.benchmark.sessionrun``).

Exit status: 0; 1 when a session or the check fails or a file cannot be written; 2 for a bad
argument; 130 after Ctrl+C.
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
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from flopshot.benchmark import vision4, vision4_compare
from flopshot.benchmark.interface import resolve_analysis
from flopshot.benchmark.runner import run_benchmark
from flopshot.benchmark.sessionrun import run_sessions, worker_detector, write_text_atomic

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
    r.add_argument(
        "--profile",
        type=_names,
        default=None,
        help="only these profiles of each set; a set with no profile left is not run (all the "
        "profiles of each set)",
    )
    r.add_argument(
        "--any-profile",
        action="store_true",
        help="run each set with the profiles of --profile, also with a profile that the plan "
        "does not use for the set",
    )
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
    r.add_argument(
        "--note",
        default="",
        help='a text for the row "Note" of the report (kept in run.json), for example where '
        "the sessions were rendered",
    )
    r.add_argument("--check", action="store_true", help="do the check of the targets")
    rep = sub.add_parser(
        "report", help="make cells.csv and the Markdown report from shots.csv and run.json"
    )
    rep.add_argument("--data", type=Path, required=True)
    rep.add_argument("--doc", type=Path, required=True)
    c = sub.add_parser("check", help="the check of the targets on the data tables")
    c.add_argument("--data", type=Path, required=True)
    c.add_argument("--part", choices=list(vision4.PARTS), default=None, help="(of run.json)")
    vision4_compare.add_parser(sub)
    return p


# ---------------------------------------------------------------- one session (a process)


def _job(set_name: str, profile: str, distance: float, count: int | None, size: str) -> Any:
    """The job of the set (each set of the part has one session)."""
    from flopshot.synth.sets.build import jobs

    (job,) = jobs(sets=[set_name], profiles=[profile], distances=[distance], size=size, count=count)
    return job


def session_base(work: Path, job: Any) -> Path:
    """The folder in ``work`` for the session of ``job``: its size, count and spec hash are in
    the name, thus two sessions of a different count or spec never use the same folder."""
    from flopshot.synth.sets.manifest import spec_digest

    return Path(work) / f"{job.size}-{job.count}-{spec_digest(job)[:12]}"


def usable_entry(work: Path, job: Any, entry: Any) -> dict[str, Any] | None:
    """``entry`` (of the index of ``work``) if the session of ``job`` can be used again: the
    same size, count and spec hash, and its folder exists. Else None."""
    from flopshot.synth.sets.manifest import spec_digest

    if not isinstance(entry, dict):
        return None
    if (
        entry.get("size") != job.size
        or entry.get("count") != job.count
        or entry.get("spec") != spec_digest(job)
    ):
        return None
    folder = str(entry.get("folder") or "")
    return entry if folder and (Path(work) / folder).is_dir() else None


def one_session(
    work: str,
    set_name: str,
    profile: str,
    distance: float,
    count: int | None,
    size: str,
    old: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Make (or use again) the session of one set, profile and distance, and run the benchmark
    on it. Runs in a process of the pool: it returns only plain data.

    ``old``: the entry of the index for this session that the main process found usable
    (``usable_entry``), or None. This function does not read or write the index ``sets.json``:
    only the main process does that (on Windows a file that one process reads cannot be
    replaced by another process)."""
    from flopshot.synth.sets.build import write_job
    from flopshot.synth.sets.manifest import index_entry

    job = _job(set_name, profile, distance, count, size)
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
            # A session of a stopped run with the same spec hash: not in the index, made again.
            # A session of another count or spec is in another folder and stays.
            shutil.rmtree(root)
        t0 = time.perf_counter()
        session = write_job(job, base)
        render_s = time.perf_counter() - t0
        made_s = render_s
        folder = session.folder
        entry = index_entry(job, out, folder, render_s)
    t0 = time.perf_counter()
    analysis = resolve_analysis("auto")
    detector = worker_detector()
    if detector is not None:
        analyse = analysis.analyse
        analysis = replace(analysis, analyse=lambda inp, _detector=None: analyse(inp, detector))
    run = run_benchmark([folder], analysis, write_results=False)
    analysis_s = time.perf_counter() - t0
    shots = [
        vision4.shot_of(
            o,
            run.rows,
            profile=profile,
            set_name=set_name,
            seed=job.seed,
            analysis_ms=run.durations_ms.get((o.session, o.record)),
        )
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
        # The render time of the run that made the session (None: not known).
        "made_s": None if made_s is None else float(made_s),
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


def computer() -> dict[str, Any]:
    """The computer of the run, for ``run.json``: the times of two reports can be compared only
    with it. ``processor``: the name of the processor, "" if it is not known."""
    name = ""
    try:
        # Linux: ``platform.processor`` gives no name there.
        for line in Path("/proc/cpuinfo").read_text(encoding="utf-8").splitlines():
            key, _, value = line.partition(":")
            if key.strip() == "model name":
                name = value
                break
    except (OSError, ValueError):
        pass
    name = " ".join((name or platform.processor()).split())
    if name in (platform.machine(), "unknown"):
        name = ""  # only the type of the processor (``platform`` of ``run.json`` has it)
    return {"cpu_count": os.cpu_count(), "processor": name}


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


def plan_profiles(
    sets: Sequence[str], profiles: Sequence[str] | None, any_profile: bool = False
) -> dict[str, list[str]]:
    """The profiles of each set of the run: those of the set (``vision4.profiles_of``) that are
    in ``profiles`` (None: all of them). A set with no profile left is not in the result.
    ``any_profile``: ``profiles`` for each set."""
    if profiles is None:
        return {s: list(vision4.profiles_of(s)) for s in sets}
    if any_profile:
        return {s: list(dict.fromkeys(profiles)) for s in sets}
    out = {s: [p for p in vision4.profiles_of(s) if p in profiles] for s in sets}
    return {s: ps for s, ps in out.items() if ps}


def do_run(args: argparse.Namespace) -> int:
    from flopshot.synth.sets.build import INDEX_FILE
    from flopshot.synth.sets.manifest import read_json
    from flopshot.synth.sets.plan import SCALES, SETS
    from flopshot.synth.sets.profiles import PROFILES

    part = vision4.PARTS[args.part]
    sets = args.sets or list(part.sets)
    count = args.count if args.count is not None else part.count
    bad = [s for s in sets if s not in SETS]
    bad += [p for p in args.profile or () if p not in PROFILES]
    if args.any_profile and not args.profile:
        bad.append("--any-profile without --profile")
    if bad or args.jobs < 1 or (count is not None and count < 1):
        print(
            f"flopshot-benchmark-v4: bad arguments: {', '.join(bad) or 'count or jobs'}",
            file=sys.stderr,
        )
        return 2
    plan = plan_profiles(sets, args.profile, args.any_profile)
    left_out = [s for s in sets if s not in plan]
    if left_out:
        print(
            f"Not run, the plan has no profile of --profile for the set: {', '.join(left_out)} "
            "(--any-profile runs them)",
            file=sys.stderr,
        )
    if not plan:
        print("flopshot-benchmark-v4: no set to run", file=sys.stderr)
        return 2
    sets = list(plan)
    profiles = vision4.profile_order(p for ps in plan.values() for p in ps)
    work: Path = args.work
    work.mkdir(parents=True, exist_ok=True)
    todo = [(s, p, d) for p in profiles for s in sets if p in plan[s] for d in args.distance]
    try:
        # The index is read here one time. The processes of the pool get the entry of their
        # session and do not open the index: only this process writes it (finding F1 of the
        # review of pull request #229).
        index = read_json(work / INDEX_FILE).get("sessions") or {}
        olds = []
        for s, p, d in todo:
            job = _job(s, p, d, count, args.size)
            olds.append(usable_entry(work, job, index.get(job.key)))
    except (OSError, ValueError) as exc:
        print(f"flopshot-benchmark-v4: {exc}", file=sys.stderr)
        return 1
    t_all = time.perf_counter()
    results: list[dict[str, Any]] = []
    scale = SCALES[args.size]
    machine = computer()

    def meta_of(complete: bool) -> dict[str, Any]:
        made = [r["made_s"] for r in results]
        return {
            "part": part.name,
            "created_utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "commit": commit_text(),
            "versions": _merge_versions(results),
            "profiles": profiles,
            "distances_m": list(args.distance),
            "count": count,
            "image_size": f"{round(1280 * scale)} x {round(800 * scale)}",
            "sets": {
                name: {
                    "seed": _set_seed(name),
                    "session_seeds": sorted(
                        {r["session_seed"] for r in results if r["set"] == name}
                    ),
                    "profiles": plan[name],
                }
                for name in sets
            },
            "jobs": args.jobs,
            "complete": complete,
            "sessions_done": len(results),
            "sessions_total": len(todo),
            "time_s": {
                "wall": round(time.perf_counter() - t_all, 1),
                # The render of the run that made each session (an earlier run: the time of
                # the index); None if a time is not known.
                "render": None if any(m is None for m in made) else round(sum(made), 1),
                "render_in_run": round(sum(r["render_s"] for r in results), 1),
                "analysis": round(sum(r["analysis_s"] for r in results), 1),
            },
            "platform": (
                f"{platform.system()} {platform.machine()}, Python {platform.python_version()}"
            ),
            "computer": machine,
            "command": "flopshot-benchmark-v4 run --part "
            + part.name
            + (f" --count {args.count}" if args.count is not None else "")
            + (f" --set {','.join(args.sets)}" if args.sets else "")
            + (f" --profile {','.join(args.profile)}" if args.profile else "")
            + (" --any-profile" if args.any_profile else "")
            + " --distance "
            + ",".join(f"{d:g}" for d in args.distance)
            + f" --jobs {args.jobs}",
            # A text of the person who starts the run (``--note``); "" if none.
            "note": " ".join(str(args.note).split()),
        }

    def write_tables(complete: bool) -> tuple[list[vision4.Shot], dict[str, Any]]:
        shots = sorted((s for r in results for s in r["shots"]), key=vision4.sort_key)
        meta = meta_of(complete)
        vision4.write_data(args.data, shots)
        write_text_atomic(args.data / RUN_JSON, json.dumps(meta, indent=1, sort_keys=True) + "\n")
        return shots, meta

    def done(r: dict[str, Any]) -> None:
        results.append(r)
        # The tables after each session: a stopped run keeps the data of its sessions.
        write_tables(False)
        n = len(r["shots"])
        a = sum(1 for s in r["shots"] if s.all_a)
        b = sum(1 for s in r["shots"] if s.all_b)
        print(
            f"{r['key']}: {n} shots, (a) {a}, (b) {b}; render {r['render_s']:.0f} s, "
            f"analysis {r['analysis_s']:.0f} s ({len(results)} of {len(todo)})",
            flush=True,
        )

    status = run_sessions(
        "flopshot-benchmark-v4",
        one_session,
        [
            (str(work), s, p, d, count, args.size, old)
            for (s, p, d), old in zip(todo, olds, strict=True)
        ],
        work=work,
        jobs=args.jobs,
        done=done,
    )
    if status:
        return status
    try:
        shots, meta = write_tables(True)
        if args.doc is not None:
            _write_doc(args.data, args.doc, shots, meta)
    except OSError as exc:
        print(f"flopshot-benchmark-v4: a file cannot be written: {exc}", file=sys.stderr)
        return 1
    wall = meta["time_s"]["wall"]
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
    for text in vision4.scene_lines(shots):
        print(f"INFO (no rule) {text}")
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
    if args.command == "compare":
        return vision4_compare.run(args)
    try:
        shots, meta = _read(args.data)
    except (OSError, ValueError, KeyError) as exc:
        print(f"flopshot-benchmark-v4: cannot read the data tables: {exc}", file=sys.stderr)
        return 1
    if args.command == "report":
        try:
            # cells.csv is made from shots.csv; shots.csv and run.json do not change.
            (args.data / "cells.csv").write_text(
                vision4.cells_csv(vision4.cell_rows(shots)), encoding="utf-8", newline="\n"
            )
            _write_doc(args.data, args.doc, shots, meta)
        except OSError as exc:
            print(f"flopshot-benchmark-v4: a file cannot be written: {exc}", file=sys.stderr)
            return 1
        print(f"Report: {args.doc}")
        return 0
    return _print_check(shots, args.part or meta.get("part", "full"))


if __name__ == "__main__":
    raise SystemExit(main())
