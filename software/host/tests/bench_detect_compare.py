"""The analysis of recorded sessions with two versions of the detector: which ball observations
and which ball values change (issue #327; not a test: run it by hand).

    uv run python tests/bench_detect_compare.py dump --work FOLDER --out FILE [--jobs N]
        [--blas-threads N]
    uv run python tests/bench_detect_compare.py compare OLD NEW [--list]
    uv run python tests/bench_detect_compare.py hash --work FOLDER --out FILE [--jobs N]
        [--blas-threads N]
    uv run python tests/bench_detect_compare.py same OLD NEW

``dump`` finds each session below the folder (for example the work folder of a benchmark), runs
the analysis on each record (in the calling Python environment, thus with the detector of that
environment) and writes the ball observations, the number of club observations, the ball values
with their status, the club speed, the truth and the reasons of the spin step. ``compare`` counts
the changes for each group of records (the name of the set, the profile and the distance from the
session name), apart for the records with and without a club head in the scene. An observation is
the same only if all its fields are the same (bit for bit).

``hash`` runs only ``detect()`` on each frame (faster than ``dump``) and writes a hash of all the
fields of its result (status, balls, clubs, occluders: the exact numbers). ``same`` counts the
frames whose hash is different. It is the check of a change that must be bit-equal (issue #323).
The core set of frames of the tests (``core_set.py``) is a part of each ``hash`` run.

``--blas-threads``: the threads of the linear algebra library (1; 0: the default, one for each
processor core, as in the live analysis and in the benchmarks). The last bits of a matrix product
depend on it, and through the fits some values: compare only runs with the same number.
"""

from __future__ import annotations

import argparse
import dataclasses
import hashlib
import json
import math
import re
import sys
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

from threadpoolctl import threadpool_limits

from flopshot.analysis import analyse_record, record_input
from flopshot.analysis.detect import classic
from flopshot.storage.reader import read_session, read_shot
from flopshot.synth.calibration import SyntheticCalibrationProvider

VALUES = ("ball_speed_mps", "vla_deg", "hla_deg")
#: A value is right if its error is within these limits (reading (a) of the Vision 4 benchmark:
#: 1 % for the speed, 0.5 degrees for VLA and for HLA).
LIMITS = {"ball_speed_mps": 0.01, "vla_deg": 0.5, "hla_deg": 0.5}


def _count_step_13(ran: list[bool]) -> None:
    """Puts the result of the gate of step 13 of each frame into ``ran`` (detector 1.10.0; the
    result of the detector does not change)."""
    gate = getattr(classic, "_club_in_frame", None)
    if gate is None:
        return

    def club_in_frame(*args: Any) -> bool:
        ran.append(gate(*args))
        return ran[-1]

    classic._club_in_frame = club_in_frame


def dump_session(folder: str, threads: int = 1) -> list[dict[str, Any]]:
    out = []
    ran: list[bool] = []
    if getattr(classic, "_counted", None) is None:
        _count_step_13(ran)
        classic._counted = ran  # type: ignore[attr-defined]
    ran = classic._counted  # type: ignore[attr-defined]
    with threadpool_limits(limits=threads or None, user_api="blas"):
        session = read_session(Path(folder))
        provider = SyntheticCalibrationProvider()
        for ref in session.records:
            record = read_shot(ref.path, load_images=True)
            ran.clear()
            res = analyse_record(record_input(session, ref.path, record, provider))
            truth = json.loads((ref.path / "truth.json").read_text(encoding="utf-8"))
            row: dict[str, Any] = {
                "group": re.sub(r"^\d{4}-\d\d-\d\d_\d{6}_", "", Path(folder).name),
                "session": str(Path(folder)),
                "record": ref.path.name,
                "club_in_scene": "club" in truth["objects"],
                "balls": [[dataclasses.asdict(b) for b in d.balls] for d in res.detections],
                "clubs": [[round(c.confidence, 3) for c in d.clubs] for d in res.detections],
                # Each field of each frame: status, balls, clubs, background, occluders.
                "all_fields": hashlib.sha256(
                    repr([dataclasses.asdict(d) for d in res.detections]).encode()
                ).hexdigest(),
                "flags": [f.name for f in res.quality.flags],
                "step_13": sum(ran),
                "values": {},
                "truth": {k: truth["shot"][k] for k in VALUES},
            }
            for k in VALUES:
                v = res.quality.values.get(k)
                row["values"][k] = None if v is None else [v.value, v.status, v.uncertainty]
            v = res.quality.values.get("club_speed_mps")
            row["club_speed"] = None if v is None else [v.value, v.status, v.uncertainty]
            row["club_speed_truth"] = truth["shot"].get("club_speed_mps")
            m = getattr(res, "spin_measurement", None)
            if m is not None:
                row["spin"] = [m.reason, [im.reason for im in m.images]]
            out.append(row)
    return out


def dump(work: Path, out: Path, jobs: int, threads: int) -> None:
    folders = [str(p.parent) for p in sorted(work.rglob("session.json", recurse_symlinks=True))]
    with ProcessPoolExecutor(jobs) as pool:
        rows = [
            r for part in pool.map(dump_session, folders, [threads] * len(folders)) for r in part
        ]
    data = {"detector": classic.DETECTOR_VERSION, "rows": rows}
    out.write_text(json.dumps(data), encoding="utf-8")


class _Keep(classic.ClassicDetector):
    """Keeps the image and the context of each frame."""

    def __init__(self) -> None:
        self.frames: list[tuple[Any, Any]] = []

    def detect(self, image: Any, context: Any) -> Any:
        self.frames.append((image, context))
        return self._result(context, "dark", (), (), 0.0)


def _frame_hash(image: Any, context: Any) -> str:
    out = dataclasses.asdict(classic.ClassicDetector().detect(image, context))
    return hashlib.sha256(repr(out).encode()).hexdigest()


def hash_session(folder: str, threads: int) -> dict[str, str]:
    out = {}
    with threadpool_limits(limits=threads or None, user_api="blas"):
        if folder == "core":
            import core_set
            import test_analysis_detect_synth as synth

            names = core_set.names("shot")
            for k, f in enumerate(synth.core_frames(names)):
                name = f"core/{names[k // 2]}/{f.camera}"
                out[name] = _frame_hash(f.image, f.context)
                if f.blurred is not None:
                    out[name + "_blur"] = _frame_hash(f.blurred, f.context)
            return out
        session = read_session(Path(folder))
        provider = SyntheticCalibrationProvider()
        for ref in session.records:
            keep = _Keep()
            record = read_shot(ref.path, load_images=True)
            analyse_record(record_input(session, ref.path, record, provider), detector=keep)
            for image, context in keep.frames:
                name = f"{folder}/{ref.path.name}/{context.camera}{context.frame}"
                out[name] = _frame_hash(image, context)
    return out


def hash_frames(work: Path, out: Path, jobs: int, threads: int) -> None:
    folders = [str(p.parent) for p in sorted(work.rglob("session.json", recurse_symlinks=True))]
    folders.insert(0, "core")
    with ProcessPoolExecutor(jobs) as pool:
        parts = list(pool.map(hash_session, folders, [threads] * len(folders)))
    frames = {k: v for part in parts for k, v in part.items()}
    out.write_text(json.dumps(frames), encoding="utf-8")


def same(old_file: Path, new_file: Path) -> str:
    old, new = (json.loads(f.read_text(encoding="utf-8")) for f in (old_file, new_file))
    changed = [k for k in old if new.get(k) != old[k]]
    core = sum(k.startswith("core/") for k in old)
    text = f"{len(old)} and {len(new)} frames ({core} of the core set), different: {len(changed)}"
    return "\n".join([text, *changed[:20]])


def error(row: dict[str, Any], key: str) -> float | None:
    """The error of a value relative to its limit; ``None`` without a value."""
    v = row["values"][key]
    if v is None or v[0] is None:
        return None
    e = v[0] - row["truth"][key]
    if key == "ball_speed_mps":
        e /= row["truth"][key]
    return e / LIMITS[key]


def _state(row: dict[str, Any]) -> str:
    """``right``: the three values are there and inside the limits; ``wrong``; ``none``."""
    errors = [error(row, k) for k in VALUES]
    if any(e is None for e in errors):
        return "none"
    return "right" if all(abs(e) <= 1.0 for e in errors if e is not None) else "wrong"


def _same(a: Any, b: Any) -> bool:
    return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def compare(old_file: Path, new_file: Path, show: bool) -> str:
    old = json.loads(old_file.read_text(encoding="utf-8"))
    new = json.loads(new_file.read_text(encoding="utf-8"))
    index = {(r["session"], r["record"]): r for r in old["rows"]}
    groups: dict[tuple[bool, str], Counter[str]] = defaultdict(Counter)
    listed = []
    for r in new["rows"]:
        o = index.get((r["session"], r["record"]))
        if o is None:
            continue
        c = groups[r["club_in_scene"], r["group"]]
        c["records"] += 1
        c["shots with a changed field"] += o.get("all_fields") != r.get("all_fields")
        c["frames with step 13"] += r["step_13"]
        for fo, fn in zip(o["balls"], r["balls"], strict=True):
            c["obs old"] += len(fo)
            c["obs new"] += len(fn)
            so, sn = ({json.dumps(b, sort_keys=True) for b in f} for f in (fo, fn))
            c["obs lost or changed"] += len(so - sn)
            c["obs new or changed"] += len(sn - so)
        status = {k: (o["values"][k] or [None] * 3)[1] for k in VALUES}
        status_new = {k: (r["values"][k] or [None] * 3)[1] for k in VALUES}
        c["shots status changed"] += status != status_new
        c["shots value changed"] += not _same(
            [(o["values"][k] or [None])[0] for k in VALUES],
            [(r["values"][k] or [None])[0] for k in VALUES],
        )
        c[f"old {_state(o)}"] += 1
        c[f"new {_state(r)}"] += 1
        c["old measured"] += sum(s == "measured" for s in status.values())
        c["new measured"] += sum(s == "measured" for s in status_new.values())
        for name, row in (("old", o), ("new", r)):
            for k in VALUES:
                v, e = row["values"][k], error(row, k)
                c[f"{name} measured wrong"] += bool(
                    v and v[1] == "measured" and e is not None and abs(e) > 1.0
                )
        c["club speed changed"] += not _same(o["club_speed"], r["club_speed"])
        for name, row in (("old", o), ("new", r)):
            v, t = row["club_speed"], row["club_speed_truth"]
            if t is not None and v is not None and v[0] is not None:
                c[f"{name} club speed"] += 1
                c[f"{name} club speed in 3 %"] += abs(v[0] / t - 1.0) <= 0.03
            c[f"{name} image reason club"] += (row.get("spin") or [None, []])[1].count("club")
            c[f"{name} image without reason"] += (row.get("spin") or [None, []])[1].count(None)
        if not _same(o["values"], r["values"]):
            listed.append((o, r))
    keys = [
        "records",
        "frames with step 13",
        "obs old",
        "obs new",
        "obs lost or changed",
        "obs new or changed",
    ]
    keys += ["shots value changed", "shots status changed"]
    keys += [f"{n} {s}" for s in ("right", "wrong", "none") for n in ("old", "new")]
    keys += [f"{n} {s}" for s in ("measured", "measured wrong") for n in ("old", "new")]
    keys += ["club speed changed"]
    for text in ("club speed", "club speed in 3 %", "image reason club", "image without reason"):
        keys += [f"{n} {text}" for n in ("old", "new")]
    lines = [f"Detector {old['detector']} -> {new['detector']}", ""]
    lines.append("| Club head | Session | " + " | ".join(keys) + " |")
    lines.append("|" + " --- |" * (len(keys) + 2))
    for club in (False, True):
        total: Counter[str] = Counter()
        for (g_club, name), c in sorted(groups.items()):
            if g_club == club:
                total.update(c)
                cells = " | ".join(str(c[k]) for k in keys)
                lines.append(f"| {'yes' if club else 'no'} | {name} | {cells} |")
        if total:
            cells = " | ".join(str(total[k]) for k in keys)
            lines.append(f"| {'yes' if club else 'no'} | **all** | {cells} |")
    if show:
        lines.append("")
        for o, r in listed:
            text = []
            for k in VALUES:
                a, b = o["values"][k], r["values"][k]
                if not _same(a, b):
                    text.append(f"{k} {_text(a)} -> {_text(b)} (truth {r['truth'][k]:.4g})")
            club = "club" if r["club_in_scene"] else "no club"
            lines.append(f"- {r['group']} {r['record']} ({club}): " + "; ".join(text))
    return "\n".join(lines) + "\n"


def _text(v: Any) -> str:
    if v is None or v[0] is None or not math.isfinite(v[0]):
        return "none"
    return f"{v[0]:.4g} {v[1]}"


def main() -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    sub = ap.add_subparsers(dest="command", required=True)
    p = sub.add_parser("dump")
    p.add_argument("--work", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--jobs", type=int, default=1)
    p.add_argument("--blas-threads", type=int, default=1)
    p = sub.add_parser("compare")
    p.add_argument("old", type=Path)
    p.add_argument("new", type=Path)
    p.add_argument("--list", action="store_true")
    p = sub.add_parser("hash")
    p.add_argument("--work", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--jobs", type=int, default=1)
    p.add_argument("--blas-threads", type=int, default=1)
    p = sub.add_parser("same")
    p.add_argument("old", type=Path)
    p.add_argument("new", type=Path)
    a = ap.parse_args()
    if a.command == "dump":
        dump(a.work, a.out, a.jobs, a.blas_threads)
    elif a.command == "hash":
        hash_frames(a.work, a.out, a.jobs, a.blas_threads)
    elif a.command == "same":
        print(same(a.old, a.new))
    else:
        print(compare(a.old, a.new, a.list))
    return 0


if __name__ == "__main__":
    sys.exit(main())
