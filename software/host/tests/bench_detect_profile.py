"""The time of the detector by step (issue #323; not a test: run it by hand on a computer without
other work).

    uv run python tests/bench_detect_profile.py --work FOLDER [--every N] [--runs N]
        [--blas-threads N] [--records N] [--out FILE]

It reads each session below the folder and runs ``detect()`` on each frame with the context of the
pipeline, one frame at a time. The time of a step is the time in its functions without the steps
that it calls (the refinement of a circle of step 10 is in the line of step 10, not of step 6a).
The number of a frame is the smallest time of ``--runs`` runs, for each step alone. Then it
measures ``analyse_record`` for the full record (the condition of the live analysis: the frames of
the two cameras run at the same time in two threads), and the frames of the same record one after
the other in one thread: the threads of Python can wait for each other, thus two threads are not
always faster. ``--blas-threads`` 0 (the default) does not
change the number of threads of the linear algebra library (the live analysis: one for each
processor core). The records of a session with a club head in the scene, and those of a marked ball,
are in groups of their own.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import platform
import sys
import time
from collections import defaultdict
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import numpy as np
from threadpoolctl import threadpool_info, threadpool_limits

from flopshot.analysis import analyse_record, pipeline, record_input
from flopshot.analysis.detect import classic, clublight, overlap
from flopshot.storage.reader import read_session, read_shot
from flopshot.synth.calibration import SyntheticCalibrationProvider

#: (module, function, step). A function that calls a different one of the list does not count the
#: time of it. ``refine_circle`` has the step of its caller.
STEPS: tuple[tuple[Any, str, str], ...] = (
    (classic, "find_regions", "1 to 3a regions"),
    (classic, "_edge_circle", "4 to 6 edge points, circle"),
    (classic, "_observe_step5", "6a refinement"),
    (classic, "_step_10_candidates", "10 circle search"),
    (classic, "_finish_step_10", "10 refinements"),
    (classic, "balls_in_chain", "12 joint fit"),
    (overlap, "_outline_start", "12 start"),
    (classic, "closed_pixels", "9 club head"),
    (classic, "clubs_and_shaft", "9 club head"),
    (classic, "find_clubs", "9 club head"),
    (classic, "long_shaft", "13 gate (shaft)"),
    (classic, "balls_in_club_light", "13 refinements"),
    (clublight, "edge_pixels", "13 edge pixels, votes"),
    (clublight, "circle_candidates", "13 edge pixels, votes"),
    (clublight, "sphere_pixels", "13 pixels of the sphere"),
    (classic, "_lost_masks", "11 saturated core"),
    (classic, "balls_in_saturated_core", "11 saturated core"),
)
OTHER = "other"


class Clock:
    """The time of each step of one call (exclusive), from wrappers around the functions."""

    def __init__(self) -> None:
        self.times: dict[str, float] = defaultdict(float)
        self._stack: list[str] = []
        self._last = 0.0

    def _switch(self) -> None:
        now = time.perf_counter()
        if self._stack:
            self.times[self._stack[-1]] += now - self._last
        self._last = now

    def wrap(self, fn: Callable[..., Any], step: str) -> Callable[..., Any]:
        def timed(*args: Any, **kw: Any) -> Any:
            self._switch()
            self._stack.append(step)
            try:
                return fn(*args, **kw)
            finally:
                self._switch()
                self._stack.pop()

        return timed

    @contextlib.contextmanager
    def on(self) -> Iterator[None]:
        saved = [(m, name, getattr(m, name)) for m, name, _ in STEPS if hasattr(m, name)]
        steps = {(id(m), name): step for m, name, step in STEPS}
        for m, name, fn in saved:
            setattr(m, name, self.wrap(fn, steps[id(m), name]))
        try:
            yield
        finally:
            for m, name, fn in saved:
                setattr(m, name, fn)

    def detect(self, image: np.ndarray, context: Any) -> dict[str, float]:
        self.times = defaultdict(float)
        run = self.wrap(classic.ClassicDetector().detect, OTHER)
        with self.on():
            run(image, context)
        return dict(self.times)


class _Keep(classic.ClassicDetector):
    """Keeps the image and the context of each frame."""

    def __init__(self) -> None:
        self.frames: list[tuple[np.ndarray, Any]] = []

    def detect(self, image: np.ndarray, context: Any) -> Any:
        self.frames.append((image, context))
        return self._result(context, "dark", (), (), 0.0)


def measure(work: Path, every: int, runs: int, records: int) -> dict[str, dict[str, Any]]:
    groups: dict[str, dict[str, Any]] = {}
    provider = SyntheticCalibrationProvider()
    clock = Clock()
    for path in sorted(work.rglob("session.json", recurse_symlinks=True)):
        session = read_session(path.parent)
        refs = list(session.records)[::every]
        for ref in refs[:records] if records else refs:
            record = read_shot(ref.path, load_images=True)
            inp = record_input(session, ref.path, record, provider)
            keep = _Keep()
            pipeline.analyse_record(inp, detector=keep)
            truth = json.loads((ref.path / "truth.json").read_text(encoding="utf-8"))
            ball = "marked" if truth["scene"]["ball"] != "ball" else "plain"
            club = "club" if "club" in truth["objects"] else "no club"
            name = f"{truth['geometry']['distance_m']:.1f} m, {ball}, {club}"
            g = groups.setdefault(
                name, {"frames": [], "detect": [], "shots": [], "stage": [], "serial": []}
            )
            for image, context in keep.frames:
                best: dict[str, float] = {}
                whole = []
                for _ in range(runs):
                    t = clock.detect(image, context)
                    whole.append(sum(t.values()))
                    for k, v in t.items():
                        best[k] = min(v, best.get(k, v))
                g["frames"].append(best)
                g["detect"].append(min(whole))
            serial = []
            for _ in range(runs):
                t0 = time.perf_counter()
                for image, context in keep.frames:
                    classic.ClassicDetector().detect(image, context)
                serial.append(time.perf_counter() - t0)
            g["serial"].append(min(serial))
            shot = []
            stage: list[float] = []
            frames = pipeline.detect_frames

            def detect_frames(
                *args: Any, _run: Any = frames, _stage: list[float] = stage, **kw: Any
            ) -> Any:
                t0 = time.perf_counter()
                try:
                    return _run(*args, **kw)
                finally:
                    _stage.append(time.perf_counter() - t0)

            pipeline.detect_frames = detect_frames
            try:
                for _ in range(runs):
                    t0 = time.perf_counter()
                    analyse_record(inp)
                    shot.append(time.perf_counter() - t0)
            finally:
                pipeline.detect_frames = frames
            g["shots"].append(min(shot))
            g["stage"].append(min(stage))
    return groups


def report(groups: dict[str, dict[str, Any]]) -> str:
    lines = []
    for name, g in sorted(groups.items()):
        steps = sorted({s for f in g["frames"] for s in f})
        total = sum(g["detect"])
        d = 1e3 * np.array(g["detect"])
        lines += [
            f"### {name} ({len(g['shots'])} shots, {len(g['frames'])} frames)",
            "",
            "| Step | Frames | Median (ms) | Largest (ms) | Mean (ms) | Share |",
            "| --- | --- | --- | --- | --- | --- |",
        ]
        for step in steps:
            t = 1e3 * np.array([f.get(step, 0.0) for f in g["frames"]])
            share = 1e-3 * t.sum() / total
            lines.append(
                f"| {step} | {np.count_nonzero(t)} | {np.median(t):.0f} | {t.max():.0f} "
                f"| {t.mean():.0f} | {100 * share:.0f} % |"
            )
        lines.append(
            f"| `detect()` | {d.size} | {np.median(d):.0f} | {d.max():.0f} | {d.mean():.0f} | |"
        )
        for what, t in (
            ("`detect()`, the frames of a shot one after the other", g["serial"]),
            ("`analyse_record`, the frames of a shot in two threads", g["stage"]),
            ("`analyse_record`, a shot", g["shots"]),
        ):
            t = 1e3 * np.array(t)
            lines += [
                "",
                f"{what}: median {np.median(t):.0f} ms, 90 % "
                f"{np.percentile(t, 90):.0f} ms, largest {t.max():.0f} ms, above 2 s: "
                f"{np.count_nonzero(t > 2000)} of {t.size}",
            ]
        lines.append("")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("--work", type=Path, required=True)
    ap.add_argument("--every", type=int, default=1)
    ap.add_argument("--records", type=int, default=0)
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--blas-threads", type=int, default=0)
    ap.add_argument("--out", type=Path)
    a = ap.parse_args()
    limit = a.blas_threads or None
    with threadpool_limits(limits=limit, user_api="blas"):
        threads = [i["num_threads"] for i in threadpool_info() if i["user_api"] == "blas"]
        groups = measure(a.work, a.every, a.runs, a.records)
    text = (
        f"Processors: {os.cpu_count()}, {platform.system()}. "
        f"Threads of the linear algebra libraries: {threads}\n\n" + report(groups)
    )
    print(text)
    if a.out:
        a.out.write_text(json.dumps(groups), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
