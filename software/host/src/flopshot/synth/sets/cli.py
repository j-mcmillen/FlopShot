"""The command ``flopshot-synth sets``: make the fixed shot sets of the benchmark.

    flopshot-synth sets <output folder> [--set NAME] [--distance 0.5,0.6,0.7]
                        [--profile study|study-7|measured|measured-7|default|all]
                        [--size full|ci]
                        [--scale S] [--count N] [--workers N|auto]
    flopshot-synth sets <output folder> --verify
    flopshot-synth sets --list

A run writes the sessions into ``<output>/<profile>/<set>/<distance>/`` and adds each session
to the index ``<output>/sets.json`` with its hashes. A session that the index has is not
written again (a stopped run continues). For each session that the run must write, the command
looks for a folder of that session that the index does not have (a run that stopped during the
session). Such a folder stops the run with the exit status 1: remove the folder that the
message names, then start again. The command does not look for more folders of a session that
the index has. If the folder of a session that the run writes is not on the disk, the run
removes its old entry from the index before it writes the session. ``--verify`` checks the
sessions of the index against the files, the code and the manifest. ``--write-manifest`` puts
the hashes of the run into the manifest (for the owner of the sets, after a change of the
generator).

The spin sets of Vision 8 (``plans.SPIN_SETS``; the benchmark ``flopshot-benchmark-v8`` makes
them) can also be made with ``--set``. ``--list`` shows them. They are not in the manifest of
the package: ``--verify`` checks their files and their spec against the index only, and
``--write-manifest`` does not put them into the manifest.
"""

from __future__ import annotations

import argparse
import math
import re
import sys
import time
from collections.abc import Sequence
from concurrent.futures import BrokenExecutor
from datetime import datetime
from pathlib import Path
from typing import Any

from flopshot.storage.names import session_folder_name
from flopshot.synth.cli import BROKEN_WORKER, WORKERS_HELP, workers_arg, workers_default
from flopshot.synth.constants import DISTANCE_MAX_M, DISTANCE_MIN_M
from flopshot.synth.parallel import RenderPool
from flopshot.synth.session import SessionRenders
from flopshot.synth.sets import plan as plans
from flopshot.synth.sets.build import INDEX_FILE, Job, distance_text, jobs, render_ahead, write_job
from flopshot.synth.sets.manifest import (
    MANIFEST_PATH,
    add_to_index,
    entries_of,
    index_entry,
    load_manifest,
    read_json,
    update_manifest,
    verify,
    write_json,
)
from flopshot.synth.sets.profiles import DEFAULT_PROFILE, PROFILES


def _distances(text: str) -> list[float]:
    out = []
    for part in text.split(","):
        if not part.strip():
            continue
        value = float(part)
        if not math.isfinite(value) or not DISTANCE_MIN_M <= value <= DISTANCE_MAX_M:
            raise argparse.ArgumentTypeError(
                f"each distance must be {DISTANCE_MIN_M} m to {DISTANCE_MAX_M} m"
            )
        out.append(value)
    if not out:
        raise argparse.ArgumentTypeError("give one distance or more")
    return out


def add_parser(sub: argparse._SubParsersAction) -> argparse.ArgumentParser:  # type: ignore[type-arg]
    s = sub.add_parser(
        "sets",
        help="make the fixed shot sets of the benchmark (task V2-T4)",
        description="Make the fixed shot sets of the benchmark from fixed seeds. Each run "
        "gives the same images. The sets: "
        + ", ".join(plans.SETS)
        + ". The spin sets of Vision 8 (only with --set; not in the manifest): "
        + ", ".join(plans.SPIN_SETS)
        + ".",
    )
    s.add_argument("output", type=Path, nargs="?", help="the output folder of the sets")
    s.add_argument(
        "--set",
        dest="sets",
        action="append",
        default=None,
        metavar="NAME",
        help="only this set (more than one: give the option again, or names with commas)",
    )
    s.add_argument(
        "--distance",
        type=_distances,
        default=list(plans.DISTANCES_M),
        help="the distances, m, with commas (0.5,0.6,0.7)",
    )
    s.add_argument(
        "--profile",
        choices=[*PROFILES, "all"],
        default=DEFAULT_PROFILE,
        help="the camera arrangement and the flash pattern; measured and measured-7: the "
        "measured unit of the owner (the real lenses with their distortion) with the pattern "
        "of study and of study-7; all: each profile (study)",
    )
    s.add_argument(
        "--size",
        choices=plans.SIZES,
        default="full",
        help="full: the counts of the benchmark, 1280 x 800; ci: few shots, 320 x 200 (full)",
    )
    s.add_argument("--scale", type=float, default=None, help="another image scale, 0 to 1")
    s.add_argument(
        "--count",
        type=int,
        default=None,
        help="another number of shots for each set and distance (of sessions for the moved sets)",
    )
    s.add_argument("--workers", type=workers_arg, default=workers_default(), help=WORKERS_HELP)
    s.add_argument("--verify", action="store_true", help="check the sessions of the output folder")
    s.add_argument(
        "--manifest", type=Path, default=MANIFEST_PATH, help="the manifest (the one of the package)"
    )
    s.add_argument(
        "--write-manifest",
        action="store_true",
        help="put the hashes of the sessions of the output folder into the manifest",
    )
    s.add_argument("--list", action="store_true", help="show the sets and stop")
    return s


def _set_names(values: Sequence[str] | None) -> list[str] | None:
    if not values:
        return None
    return [n.strip() for v in values for n in v.split(",") if n.strip()]


def _list() -> int:
    for title, sets in (
        ("The sets of the manifest:", plans.SETS),
        ("The spin sets of Vision 8 (only with --set; not in the manifest):", plans.SPIN_SETS),
    ):
        print(title)
        for name, d in sets.items():
            unit = "sessions" if d.shots_per_session else "shots"
            counts = ", ".join(f"{k} {v}" for k, v in d.counts.items())
            print(f"{name}: seed {d.seed}, {counts} {unit}, objects {d.objects}")
            print(f"    {d.purpose}")
            print(f"    Used by: {d.used_by}")
    return 0


#: The parts of a session folder name: the start time, and the number at the end (if any).
_FOLDER_RE = re.compile(r"([0-9]{4}-[0-9]{2}-[0-9]{2}_[0-9]{6})_.*?(?:-([0-9]{1,9}))?")


def _is_folder_of(folder_name: str, session_name: str) -> bool:
    """True if the session writer gives the name ``folder_name`` to a session with the name
    ``session_name``, at any start time, with or without a number (``-2``) at the end."""
    m = _FOLDER_RE.fullmatch(folder_name)
    if m is None:
        return False
    try:
        start = datetime.strptime(m[1], "%Y-%m-%d_%H%M%S")
    except ValueError:
        return False
    # The number can also be a part of the session name (``study-7``): try the two.
    return any(
        folder_name == session_folder_name(start, session_name, suffix)
        for suffix in (1, int(m[2] or 1))
    )


def _existing(job: Job, out: Path) -> list[Path]:
    """The session folders of ``job`` on the disk that the index does not have. A folder that
    the index has for another key (another size or count in the same output folder) is not in
    the list."""
    root = job.folder(out)
    if not root.is_dir():
        return []
    sessions = read_json(out / INDEX_FILE).get("sessions") or {}
    known = {str(e.get("folder", "")) for e in sessions.values()}
    return sorted(
        p
        for p in root.iterdir()
        if p.is_dir()
        and _is_folder_of(p.name, job.name)
        and p.relative_to(out).as_posix() not in known
    )


def _check_keys(todo: Sequence[Job]) -> None:
    """Refuse two different jobs with the same key: the index can have only one of them. Only the
    distance can cause this. The key has the size, the profile, the set and the session name, and
    a run has one count and one scale, but the key has the distance with two decimals."""
    first: dict[str, float] = {}
    for job in todo:
        other = first.setdefault(job.key, job.distance_m)
        if other != job.distance_m:
            raise ValueError(
                f"the distances {other} m and {job.distance_m} m are the same with two decimals "
                f"({distance_text(other)}): the sessions would have the same key. Make them in "
                "two output folders"
            )


def _remove_dead_entries(job: Job, out: Path) -> None:
    """Remove from the index each entry that can have the folder of ``job`` and whose session
    folder is not on the disk (a person removed it). Do this before the session is written: the
    start time of a synthetic session is fixed, thus the new folder can get the same name. If
    the run then stops, the old entry would point to a folder with a part of a session, and the
    next run would not find it. The entry can have another key (another size or count). The
    entries of the other sessions stay, thus ``--verify`` continues to report them. The file is
    not written if there is no such entry."""
    path = out / INDEX_FILE
    index = read_json(path)
    sessions = index.get("sessions") or {}
    root = job.folder(out)
    dead = []
    for key, entry in sessions.items():
        folder = out / str(entry.get("folder", ""))
        if folder.parent == root and _is_folder_of(folder.name, job.name) and not folder.is_dir():
            dead.append(key)
    if dead:
        write_json(
            path, {**index, "sessions": {k: v for k, v in sessions.items() if k not in dead}}
        )


def _write_jobs(
    todo: Sequence[Job],
    out: Path,
    index: dict[str, Any],
    times: dict[str, float],
    pool: RenderPool | None,
) -> tuple[int, int]:
    """Write the sessions of ``todo`` that the index does not have. Gives the exit code and the
    number of written sessions. With a pool, the workers get the tasks of the next sessions
    while a session is written (``render_ahead``)."""
    done: list[str | None] = []  # why a job is not written (None: write it)
    keys: set[str] = set()
    for job in todo:
        if job.key in keys:
            # The same job again (``--distance 0.5,0.5``; ``_check_keys``: not another job).
            done.append("given more than one time in this command, used one time")
        elif _in_index(job, out, index):
            done.append("in the index, not written again")
        else:
            done.append(None)
        keys.add(job.key)
    missing = [job for job, why in zip(todo, done, strict=True) if why is None]
    with render_ahead(missing, pool) as renders:
        return _write_missing(todo, done, out, times, pool, renders)


def _in_index(job: Job, out: Path, index: dict[str, Any]) -> bool:
    old = index.get(job.key)
    return old is not None and (out / str(old.get("folder", ""))).is_dir()


def _write_missing(
    todo: Sequence[Job],
    done: Sequence[str | None],
    out: Path,
    times: dict[str, float],
    pool: RenderPool | None,
    renders: SessionRenders | None,
) -> tuple[int, int]:
    written = 0
    for job, why in zip(todo, done, strict=True):
        if why is not None:
            print(f"{job.key}: {why}")
            continue
        stale = _existing(job, out)
        if stale:
            print(
                f"flopshot-synth sets: {job.folder(out)} has a session {job.name} that is not "
                "in the index (a stopped run?). Remove it, then start again. The session "
                f"{'folder' if len(stale) == 1 else 'folders'} to remove: "
                f"{', '.join(p.name for p in stale)}",
                file=sys.stderr,
            )
            return 1, written
        t0 = time.perf_counter()
        try:
            _remove_dead_entries(job, out)
            session = write_job(job, out, pool=pool, renders=renders)
            dt = time.perf_counter() - t0
            add_to_index(out, job.key, index_entry(job, out, session.folder, dt))
        except (OSError, ValueError) as exc:
            print(f"flopshot-synth sets: {job.key} was not written: {exc}", file=sys.stderr)
            return 1, written
        except BrokenExecutor as exc:
            print(
                f"flopshot-synth sets: {job.key} was not written: {BROKEN_WORKER} "
                f"({exc or 'broken pool'}). The session stays open: remove it, then start "
                "again.",
                file=sys.stderr,
            )
            return 1, written
        written += 1
        times[job.set_name] = times.get(job.set_name, 0.0) + dt
        print(f"{job.key}: {len(session.records)} shots, {dt:.1f} s", flush=True)
    return 0, written


def run(args: argparse.Namespace) -> int:
    if args.list:
        return _list()
    if args.output is None:
        print("flopshot-synth sets: give the output folder", file=sys.stderr)
        return 2
    out: Path = args.output
    if args.verify:
        try:
            checks = verify(out, load_manifest(args.manifest))
        except (OSError, ValueError, KeyError) as exc:
            print(f"flopshot-synth sets: {exc}", file=sys.stderr)
            return 1
        bad = 0
        for c in checks:
            print(f"{'OK  ' if c.ok else 'FAIL'} {c.key}")
            for line in c.lines:
                print(f"     {line}")
            bad += 0 if c.ok else 1
        print(f"{len(checks) - bad} of {len(checks)} sessions pass.")
        return 0 if bad == 0 else 1
    try:
        if args.scale is not None and not 0.0 < args.scale <= 1.0:
            raise ValueError("the scale must be more than 0 and 1 or less")
        todo = jobs(
            sets=_set_names(args.sets),
            profiles=list(PROFILES) if args.profile == "all" else [args.profile],
            distances=args.distance,
            size=args.size,
            count=args.count,
            scale=args.scale,
        )
        _check_keys(todo)
    except ValueError as exc:
        print(f"flopshot-synth sets: {exc}", file=sys.stderr)
        return 2
    index = (read_json(out / INDEX_FILE).get("sessions") or {}) if out.exists() else {}
    t_all = time.perf_counter()
    times: dict[str, float] = {}
    # One pool for all the sessions of the run (None: all in this process).
    pool = RenderPool(args.workers) if args.workers > 1 else None
    try:
        code, written = _write_jobs(todo, out, index, times, pool)
    except BaseException:
        if pool is not None:
            pool.close(abort=True)
        raise
    if pool is not None:
        pool.close()
    if code != 0:
        return code
    for name, dt in times.items():
        print(f"Set {name}: {dt:.1f} s")
    print(
        f"{written} sessions written in {time.perf_counter() - t_all:.1f} s. Index: "
        f"{out / INDEX_FILE}"
    )
    if args.write_manifest:
        spin = sorted({j.set_name for j in todo if j.set_name in plans.SPIN_SETS})
        if spin:
            print(f"The spin sets are not put into the manifest: {', '.join(spin)}")
        keys = [j.key for j in todo if j.set_name not in plans.SPIN_SETS]
        if not keys:
            print("No session of the manifest: the manifest was not written.")
            return 0
        try:
            update_manifest(args.manifest, entries_of(out, keys))
        except (OSError, ValueError) as exc:
            print(f"flopshot-synth sets: the manifest was not written: {exc}", file=sys.stderr)
            return 1
        print(f"Manifest: {args.manifest}")
    return 0
