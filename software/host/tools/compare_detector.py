"""Compares the ball images of two versions of the detector on recorded shots (issue #587).

The question: does a faster detector still find the same balls in the real shots? One command, in
the folder ``software/host`` of the checkout with the new code::

    uv run python tools/compare_detector.py <folder>...               against the code of main
    uv run python tools/compare_detector.py <folder>... --old <rev>   against another revision

A folder is a session, or a folder with sessions at any depth. The script takes the old code from
git into a temporary folder: a second checkout is not necessary, and this checkout does not
change. Then it analyses each shot with the old code and with the new code, one after the other,
each in one process with one thread. It prints one line for each shot. The last line is one of
these:

- ``SAME BALLS``: no ball image is lost, none is new, no circle moved more than ``CIRCLE_PX``, no
  uncertainty of a circle changed more than ``SIGMA_PART``, and each value of the shot has the same
  status and changed less than ``VALUE_PART`` of its uncertainty. Exit status 0.
- ``DIFFERENT``, with the list of the differences. Exit status 1.
  A ball image that is mostly hidden can move by some pixels because of a change in the last digit
  of a number: the old version does this too. Its uncertainty is then large, and the line of the
  difference tells it.
- ``NO RESULT``, with the reason: a frame cannot be read, or no frame of a stream window was
  compared, or these frames have no ball image. Only the frames of a stream window use the finder
  for dim ball images: other shots say nothing about it. Exit status 2.

An error also has the exit status 2: git, a folder without a shot, an analysis that stops, an old
revision with the same code as this folder, or one from before the compiled kernels (issue #572).

The time is that of the detect step (all the frames of the shot). The script compares the times only
if the two versions used their compiled kernels. The old code uses them only if this computer has
them in the store of the kernels (README, "The compiled kernels"): the output tells how to build
them. Code from before the store (issue #582) cannot use it. The first lines of the output tell
which code each version used. Without the kernels the balls are the same, and the time is longer.

The script writes nothing into the sessions, opens no camera and no port and sends nothing. It
reads ``truth.json`` only for the calibration of a synthetic session, as ``flopshot-analyse``.
"""

from __future__ import annotations

import argparse
import io
import json
import logging
import math
import os
import subprocess
import sys
import tarfile
import tempfile
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

HOST = Path(__file__).resolve().parents[1]
#: The parts of the repository that the old code needs: the package and the sources of its kernels.
PARTS = ("software/host/src", "software/host/native")
#: The module that the old code must have.
KERNELS = "software/host/src/flopshot/native.py"
#: The command that builds the kernels (``BUILD_COMMAND`` of ``flopshot.native``).
BUILD = "uv run python native/build_library.py"

#: The largest change of a centre and of a radius (px) that is not a difference (issue #587).
CIRCLE_PX = 0.05
#: The same for the uncertainty of the centre and of the radius, as a part of the old one.
SIGMA_PART = 0.02
#: The same for a value of the shot, as a part of its old uncertainty.
VALUE_PART = 0.1
#: Two circles of one frame are the same ball image if their centres are nearer than this part of
#: the radius.
SAME_PART = 0.5

#: The names of the changes in the text.
NAMES = {"centre": "centre", "radius": "radius", "sigma": "uncertainty"}
VALUES = (("ball_speed_mps", "speed m/s"), ("hla_deg", "HLA deg"), ("vla_deg", "VLA deg"))


class CompareError(RuntimeError):
    """The comparison is not possible. The text tells the reason."""


# ------------------------------------------------- one version: it runs with the code of PYTHONPATH


def observe(folders: Sequence[Path], calibration: str) -> dict[str, Any]:
    """The ball images and the values of each shot, with the code that ``import flopshot`` gives.
    Only functions that ``main`` had before issue #587."""
    import cv2

    from flopshot import native
    from flopshot.analysis.cli import select_calibration
    from flopshot.analysis.detect import ClassicDetector
    from flopshot.analysis.frames import frame_image
    from flopshot.analysis.pipeline import analyse_record, record_input
    from flopshot.storage import names
    from flopshot.storage.reader import list_records, read_session, read_shot

    cv2.setNumThreads(1)
    # A frame that cannot be read is in the result, not in one line of the log for each frame.
    logging.getLogger("flopshot.analysis.frames").setLevel(logging.ERROR)

    class Watch:
        """The detector, with its time and its results. The pipeline makes no threads for it."""

        def __init__(self) -> None:
            self._detector = ClassicDetector()
            self.name, self.version = self._detector.name, self._detector.version
            self.clear()

        def clear(self) -> None:
            self.time_s, self.frames = 0.0, []

        def detect(self, image: Any, ctx: Any) -> Any:
            start = time.perf_counter()
            found = self._detector.detect(image, ctx)
            self.time_s += time.perf_counter() - start
            self.frames.append(
                {
                    "frame": f"{ctx.camera}{ctx.frame}",
                    # Code from before issue #562 does not have this value.
                    "stream": bool(getattr(ctx, "stream_flashes", 0)),
                    "balls": [
                        [float(v) for v in (b.x, b.y, b.r, b.centre_sigma_px, b.r_sigma_px)]
                        for b in found.balls
                    ],
                }
            )
            return found

    detector = Watch()
    shots = []
    for folder in folders:
        found = sorted(p.parent for p in folder.rglob(names.SESSION_JSON))
        if not found:
            raise CompareError(f"{folder}: no session folder (no {names.SESSION_JSON})")
        for session_folder in found:
            session = read_session(session_folder)
            provider = select_calibration(calibration, session).provider
            for ref in list_records(session_folder):
                if ref.kind != names.SHOT:
                    continue
                shot: dict[str, Any] = {
                    "shot": f"{session_folder.name}/{ref.path.name}",
                    "error": None,
                    "values": {},
                    "unread": [],
                    "without_image": 0,
                }
                detector.clear()
                try:
                    record = read_shot(ref.path)
                    for name, camera in sorted(record.cameras.items()):
                        for f in camera.frames:
                            if f.status != "ok":  # the capture made no image
                                shot["without_image"] += 1
                            elif frame_image(f, ref.path) is None:
                                shot["unread"].append(f"{name}{f.frame}")
                    inp = record_input(session, ref.path, record, provider)
                    if not shots:  # the first use of each function takes more time
                        analyse_record(inp, detector)
                        detector.clear()
                    result = analyse_record(inp, detector)
                    for key, _ in VALUES:
                        v = result.quality.values[key]
                        shot["values"][key] = [v.status, v.value, v.uncertainty]
                except Exception as exc:
                    shot["error"] = f"{type(exc).__name__}: {exc}"
                frames = sorted(detector.frames, key=lambda f: f["frame"])
                shots.append({**shot, "time_s": detector.time_s, "frames": frames})
                print(".", end="", file=sys.stderr, flush=True)
    print(file=sys.stderr)
    return {"version": detector.version, "kernels": native.status().text, "shots": shots}


def run(source: Path, folders: Sequence[Path], calibration: str, out: Path) -> dict[str, Any]:
    """``observe`` in a new process that uses the package in the folder ``source``."""
    env = dict(os.environ, PYTHONPATH=str(source), PYTHONUTF8="1", QT_QPA_PLATFORM="offscreen")
    env |= {f"{name}_NUM_THREADS": "1" for name in ("OPENBLAS", "OMP", "MKL")}
    args = [sys.executable, str(Path(__file__).resolve()), "--observe", str(out)]
    args += [f"--calibration={calibration}", "--", *map(str, folders)]
    done = subprocess.run(args, env=env, cwd=source)
    if done.returncode != 0 or not out.exists():
        raise CompareError(f"the analysis with the code in {source} stopped (see the text above)")
    data: dict[str, Any] = json.loads(out.read_text("utf-8"))
    return data


# ------------------------------------------------------------------------------ the comparison


def compare_balls(old: Sequence[Sequence[float]], new: Sequence[Sequence[float]]) -> dict[str, Any]:
    """The ball images of one frame. Each new circle belongs to one old circle at most, the
    nearest pairs first."""
    pairs = sorted(
        (math.hypot(a[0] - b[0], a[1] - b[1]), i, k)
        for i, a in enumerate(old)
        for k, b in enumerate(new)
    )
    mine: dict[int, int] = {}
    for distance, i, k in pairs:
        if i not in mine and k not in mine.values() and distance < SAME_PART * old[i][2]:
            mine[i] = k
    out = {"lost": len(old) - len(mine), "new": len(new) - len(mine)}
    out |= {"centre": 0.0, "radius": 0.0, "sigma": 0.0, "of": 0.0}
    for i, k in mine.items():
        a, b = old[i], new[k]
        moved = math.hypot(a[0] - b[0], a[1] - b[1])
        if moved > out["centre"]:
            out["centre"], out["of"] = moved, a[3]
        out["radius"] = max(out["radius"], abs(a[2] - b[2]))
        for j in (3, 4):
            out["sigma"] = max(out["sigma"], abs(b[j] - a[j]) / max(a[j], 1e-9))
    return out


def compare_shot(old: dict[str, Any], new: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """The sums and the largest changes of one shot, and the list of its differences."""
    total = {"balls": 0, "lost": 0, "new": 0, "centre": 0.0, "radius": 0.0, "sigma": 0.0}
    faults: list[str] = []
    if old["error"] or new["error"]:
        faults.append(f"error of the analysis: old {old['error']}, new {new['error']}")
    frames = [{f["frame"]: f for f in side["frames"]} for side in (old, new)]
    for name in sorted(frames[0].keys() | frames[1].keys()):
        a, b = (side.get(name, {"balls": []})["balls"] for side in frames)
        got = compare_balls(a, b)
        total["balls"] += len(a)
        for key in ("lost", "new"):
            total[key] += got[key]
            if got[key]:
                faults.append(f"frame {name}: {got[key]} ball image(s) {key}")
        for key, limit in (("centre", CIRCLE_PX), ("radius", CIRCLE_PX), ("sigma", SIGMA_PART)):
            total[key] = max(total[key], got[key])
            if not got[key] <= limit:
                text = f"frame {name}: the {NAMES[key]} changed by "
                text += f"{100 * got[key]:.1f} %" if key == "sigma" else f"{got[key]:.4f} px"
                if key == "centre":
                    text += f" (its uncertainty is {got['of']:.2f} px)"
                faults.append(text)
    for key, _ in VALUES:
        a, b = old["values"].get(key), new["values"].get(key)
        if a is None or b is None:
            if a != b:
                faults.append(f"{key}: only one version gives it")
        elif a[0] != b[0] or (a[1] is None) != (b[1] is None):
            faults.append(f"{key}: {a[0]} {a[1]} is now {b[0]} {b[1]}")
        elif a[1] is not None and not abs(b[1] - a[1]) <= VALUE_PART * (a[2] or 0.0):
            faults.append(f"{key}: {a[1]:.4f} is now {b[1]:.4f} (uncertainty {a[2]})")
    return total, faults


def _frames(count: int) -> str:
    return "1 frame" if count == 1 else f"{count} frames"


def _times(old: dict[str, Any], new: dict[str, Any], build_old: str) -> tuple[bool, list[str]]:
    """If the times can be compared, and the lines about them. ``build_old``: the text that tells
    how the old code gets its kernels."""
    a, b = (sum(s["time_s"] for s in side["shots"]) for side in (old, new))
    without = [n for n, s in (("old", old), ("new", new)) if s["kernels"].startswith("NumPy")]
    if not without:
        low, high = max(min(a, b), 1e-9), max(a, b)
        word = "faster" if b <= a else "slower"
        return True, [f"detect step: {a:.2f} s -> {b:.2f} s ({high / low:.1f} times {word})"]
    lines = [
        f"detect step of the new code: {b:.2f} s",
        "NOTE: the times of the two versions are not compared, because the "
        f"{' and the '.join(without)} code ran without its compiled kernels (see the first lines).",
    ]
    if "new" in without:
        lines.append(f"The kernels of the new code: do this command in this folder: {BUILD}")
    elif build_old:
        lines.append(build_old)
    return False, lines


def report(old: dict[str, Any], new: dict[str, Any], build_old: str = "") -> tuple[str, int]:
    """The text of the comparison, and the exit status."""
    lines = []
    for name, side in (("old", old), ("new", new)):
        lines.append(f"{name}: detector {side['version']}, {side['kernels']}")
    names = [[s["shot"] for s in side["shots"]] for side in (old, new)]
    if names[0] != names[1]:
        raise CompareError("the two versions did not read the same shots")
    if not names[0]:
        raise CompareError("no shot in these folders")
    width = max(len(n) for n in [*names[0], "shot"])
    head = f"{'shot':{width}} balls lost new  centre  radius"
    head += "".join(f"  {text:>19}" for _, text in VALUES) + "    detect step"
    fair, about_times = _times(old, new, build_old)
    second = f"{'':{width}} (old)            px      px" + f"  {'old -> new':>19}" * len(VALUES)
    lines += ["", head, second + ("    old -> new" if fair else "    new")]
    faults, shots = [], list(zip(old["shots"], new["shots"], strict=True))
    whole = {"balls": 0, "lost": 0, "new": 0, "centre": 0.0, "radius": 0.0}
    for a, b in shots:
        got, wrong = compare_shot(a, b)
        faults += [f"{a['shot']}: {text}" for text in wrong]
        for key, value in whole.items():
            whole[key] = max(value, got[key]) if isinstance(value, float) else value + got[key]
        line = f"{a['shot']:{width}} {got['balls']:5d} {got['lost']:4d} {got['new']:3d}"
        line += f"  {got['centre']:6.4f}  {got['radius']:6.4f}"
        for key, _ in VALUES:
            two = [side["values"].get(key, [None, None])[1] for side in (a, b)]
            text = " -> ".join("-" if v is None else f"{v:.3f}" for v in two)
            line += f"  {text:>19}"
        lines.append(line + (f"  {a['time_s']:5.2f} ->" if fair else " ") + f" {b['time_s']:.2f} s")
    stream = sum(f["stream"] for s in new["shots"] for f in s["frames"])
    stream_balls = sum(
        len(f["balls"])
        for side in (old, new)
        for s in side["shots"]
        for f in s["frames"]
        if f["stream"]
    )
    unread = {a["shot"]: sorted({*a["unread"], *b["unread"]}) for a, b in shots}
    n_unread = sum(map(len, unread.values()))
    without_image = sum(b["without_image"] for _, b in shots)
    lines += [
        "",
        f"{len(shots)} shots, {whole['balls']} ball images of the old version: "
        f"{whole['lost']} lost, {whole['new']} new; largest change of a centre "
        f"{whole['centre']:.4f} px, of a radius {whole['radius']:.4f} px",
        *about_times,
        f"frames of a stream window (only they use the finder for dim ball images): {stream}",
    ]
    if without_image:
        lines.append(f"NOTE: {_frames(without_image)} got no image in the recording: not compared")
    if n_unread:
        lines += [
            "",
            "Frames that cannot be read (missing or damaged files; a4: camera a, frame 4):",
        ]
        lines += [f"  {shot}: {', '.join(names)}" for shot, names in unread.items() if names]
    if faults:
        lines += [
            "",
            "Differences (frame a4: camera a, frame 4):",
            *(f"  {text}" for text in faults),
        ]
        return "\n".join([*lines, "", "DIFFERENT"]), 1
    reasons = []
    if n_unread:
        reasons.append(f"{_frames(n_unread)} cannot be read (the list is above)")
    if not stream:
        reasons.append(
            "no frame of a stream window was compared, and only these frames use the finder for "
            "dim ball images: give a folder with shots that were recorded in stream mode"
        )
    elif not stream_balls:
        reasons.append(
            f"the two versions found no ball image in {_frames(stream)} of a stream window"
        )
    last = f"NO RESULT: {'; '.join(reasons)}" if reasons else "SAME BALLS"
    return "\n".join([*lines, "", last]), 2 if reasons else 0


# ------------------------------------------------------------------------------ the command


def _git(*args: str) -> bytes:
    try:
        done = subprocess.run(["git", *args], cwd=HOST, capture_output=True, check=True)
    except FileNotFoundError:
        raise CompareError("the program git is not found") from None
    except subprocess.CalledProcessError as exc:
        text = exc.stderr.decode("utf-8", "replace").strip()
        raise CompareError(f"git {args[0]}: {text}") from None
    return done.stdout


def old_revision() -> str:
    """The commit of ``main`` that this branch comes from. On ``main`` itself, or after the merge,
    this is the present code: give ``--old``."""
    return _git("merge-base", "HEAD", "origin/main").decode("ascii").strip()


def take_old(revision: str, folder: Path) -> Path:
    """The code of ``revision`` in ``folder``; the result is the folder of its package. An error:
    the script cannot use the revision, or it has the same code as this folder."""
    top = _git("rev-parse", "--show-toplevel").decode("utf-8").strip()
    try:
        _git("rev-parse", "--verify", f"{revision}^{{commit}}")
    except CompareError:
        raise CompareError(
            f"git does not know the revision {revision}. The command 'git fetch' gets new ones."
        ) from None
    if not _git("-C", top, "ls-tree", "-r", "--name-only", revision, "--", KERNELS):
        raise CompareError(
            f"the revision {revision} is from before the compiled kernels (issue #572): this "
            "script cannot use its code. Give a later revision."
        )
    if not _git("-C", top, "diff", "--name-only", revision, "--", *PARTS) and not _git(
        "-C", top, "ls-files", "--others", "--exclude-standard", "--", *PARTS
    ):
        raise CompareError(
            f"the code of the revision {revision} is the same as the code in this folder: there is "
            "nothing to compare. Give the revision before the change of the detector, for example "
            "--old HEAD~1 (the commit before the last one)."
        )
    data = _git("-C", top, "archive", "--format=tar", revision, *PARTS)
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        tar.extractall(folder, filter="data")
    return folder / PARTS[0]


def how_to_build(revision: str, source: Path) -> str:
    """The text that tells how the code of ``revision``, in the folder ``source``, gets its kernels
    for a comparison of the times."""
    if not (source / "flopshot" / "native_store.py").is_file():
        return (
            f"The code of {revision} is from before the store of the kernels (issue #582): it "
            "cannot use compiled kernels here. Give a later revision for a comparison of the times."
        )
    return "\n".join(
        [
            "For a comparison of the times, build the kernels of the old code one time with "
            "these commands, and then start this script again in the present folder:",
            f"    git worktree add --detach ../../../flopshot-old {revision}",
            "    cd ../../../flopshot-old/software/host",
            f"    {BUILD}",
        ]
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Do two versions of the detector find the same balls in your recorded shots?",
        epilog="The last line is SAME BALLS (exit status 0), DIFFERENT (1), or NO RESULT with the "
        "reason (2). An error also has the exit status 2. The script does not change "
        "the folders.",
    )
    parser.add_argument(
        "folders",
        type=Path,
        nargs="+",
        metavar="folder",
        help="a session folder, or a folder with session folders at any depth (for example the "
        "folder where the app saves the sessions). The shots must be from stream mode",
    )
    parser.add_argument(
        "--old",
        metavar="REV",
        help="the git revision with the old code (default: the commit of main that this branch "
        "comes from)",
    )
    parser.add_argument(
        "--calibration",
        default="auto",
        choices=("auto", "real", "synthetic", "none"),
        help="as for flopshot-analyse (default: auto)",
    )
    parser.add_argument("--observe", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    # Only paths that do not depend on the folder of the process.
    folders = [f.resolve() for f in args.folders]
    try:
        if args.observe is not None:
            text = json.dumps(observe(folders, args.calibration))
            args.observe.write_text(text, encoding="utf-8")
            return 0
        for folder in folders:
            if not folder.is_dir():
                raise CompareError(f"{folder}: no such folder")
        revision = args.old or old_revision()
        with tempfile.TemporaryDirectory(prefix="flopshot-old-") as temp:
            source = take_old(revision, Path(temp) / "old")
            print(f"the old code is {revision}", flush=True)
            old = run(source, folders, args.calibration, Path(temp) / "old.json")
            new = run(HOST / "src", folders, args.calibration, Path(temp) / "new.json")
            build_old = how_to_build(revision, source)
        text, status = report(old, new, build_old)
    except CompareError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    print(text)
    return status


if __name__ == "__main__":
    sys.exit(main())
