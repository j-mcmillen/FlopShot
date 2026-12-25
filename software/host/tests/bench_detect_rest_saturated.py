"""The circle of a very bright ball at rest (issue #318, part 2; not a test: run it by hand).

    uv run python tests/bench_detect_rest_saturated.py measure --out FILE [--jobs N] [--seeds N]
    uv run python tests/bench_detect_rest_saturated.py table FILE [FILE ...]

``measure`` renders the shots of the core set (62 m/s and 45 m/s) with the profiles ``study`` and
``measured`` at 0.5 m and 0.7 m, with a dotted ball and with a plain ball, and multiplies the light
of the frame (electrons) for each strobe energy of ``STROBES`` (e/us; the default of the simulator
is 700, the render ``x12`` of the review of pull request #312 has 4000). Each frame gets its noise for
each seed. It runs ``detect()`` on each frame and writes each circle near the ball at rest with its
error, its uncertainty and the numbers of its refinement: the fit ratio, if the fit converged, and
the part of the ring outside the circle that is saturated (``ring_saturated``).
``table`` counts the balls at rest that are found, the circles more than 1 px wrong and those more
than 3 x their uncertainty wrong.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

import core_set
import numpy as np
import test_analysis_detect_synth as synth

from flopshot.analysis.detect import classic, shading
from flopshot.blasthreads import one_blas_thread
from flopshot.synth import camera_rng, expose, render_shot

STROBES = (1000, 1750, 2600, 3000, 3500, 4000, 4500, 5000, 6000)
BASE = 1000.0
SHOTS = (
    {"speed_mps": 62.0, "vla_deg": 11.0, "hla_deg": 2.0, "phase": 0.85},
    {"speed_mps": 45.0, "vla_deg": 18.0, "hla_deg": -2.5, "phase": 0.92},
)
#: The circles nearer than this part of the radius to the ball at rest.
NEAR_FRACTION = 0.5


def ring_saturated(image: np.ndarray, x: float, y: float, r: float) -> float:
    """The part of the pixels from 2 px to 6 px outside the circle that are at 255."""
    h, w = image.shape
    yy, xx = np.mgrid[0:h, 0:w]
    d = np.hypot(xx - x, yy - y)
    ring = image[(d > r + 2.0) & (d < r + 6.0)]
    return float(np.count_nonzero(ring == 255)) / max(1, ring.size)


def rows_of(task: tuple[str, float, int, bool, int]) -> list[dict[str, Any]]:
    profile, distance, k, marked, seeds = task
    params: dict[str, Any] = {"profile": profile, "distance_m": distance, **SHOTS[k]}
    params |= {"marked": marked, "strobe_e_per_us": BASE}
    rows = []
    with one_blas_thread():
        s = core_set.shot_setup(params)
        truth = core_set._shot_truth(s)["cameras"]
        frames = render_shot(
            s.shot,
            s.geometry,
            s.rig,
            s.pattern,
            seed=0,
            strobe=s.strobe,
            extra=s.extra,
            ball=s.ball,
        )
        for cam in ("a", "b"):
            context = synth._context(s.rig, s.geometry, cam, len(s.pattern.flashes()))
            t = truth[cam]["at_rest"]
            for strobe in STROBES:
                electrons = frames.electrons[cam] * (strobe / BASE)
                for seed in range(seeds):
                    image = expose(electrons, s.rig.sensor(cam), camera_rng(300 + seed, cam))
                    rows.append(_row(image, context, t))
                    rows[-1] |= {"profile": profile, "distance": distance, "shot": k}
                    rows[-1] |= {"marked": marked, "camera": cam, "strobe": strobe, "seed": seed}
    return rows


def _row(image: np.ndarray, context: Any, t: dict[str, Any]) -> dict[str, Any]:
    fits: list[Any] = []
    refine = shading.refine_circle

    def probe(*args: Any, **kw: Any) -> Any:
        fits.append(refine(*args, **kw))
        return fits[-1]

    shading.refine_circle = probe  # type: ignore[assignment]
    try:
        balls = classic.ClassicDetector().detect(image, context).balls
    finally:
        shading.refine_circle = refine
    circles = []
    for b in balls:
        e = math.hypot(b.x - t["x"], b.y - t["y"])
        if e > NEAR_FRACTION * t["r"]:
            continue
        c = {"e": e, "er": b.r - t["r"], "s": b.centre_sigma_px, "sr": b.r_sigma_px}
        c |= {"refined": bool(b.refined), "merged": bool(b.merged), "sat": b.saturated_fraction}
        c["ring"] = ring_saturated(image, b.x, b.y, b.r)
        fit = next((f for f in fits if f is not None and f.x == b.x and f.y == b.y), None)
        if fit is not None:
            c |= {"ratio": fit.fit_ratio, "converged": fit.converged, "robust": fit.robust_dn}
            c |= {"rms": fit.rms_dn, "background": fit.background}
        circles.append({k: float(v) if isinstance(v, np.floating) else v for k, v in c.items()})
    return {
        "r": t["r"],
        "disc": classic._disc_stats(image, t["x"], t["y"], t["r"])[1],
        "ring": ring_saturated(image, t["x"], t["y"], t["r"]),
        "circles": circles,
    }


def table(files: list[Path]) -> str:
    lines = []
    for path in files:
        groups: dict[tuple[Any, ...], list[dict[str, Any]]] = defaultdict(list)
        for row in json.loads(path.read_text(encoding="utf-8")):
            groups[row["distance"], row["camera"], row["strobe"]].append(row)
        lines += [f"### {path.name}", ""]
        lines.append(
            "| Distance, camera, strobe (e/us) | Frames | Disc / ring at 255 | Found | More than "
            "1 px wrong | Largest error (px) | More than 3 x the uncertainty |"
        )
        lines.append("|" + " --- |" * 7)
        for key, g in sorted(groups.items()):
            found = [min(r["circles"], key=lambda c: c["e"]) for r in g if r["circles"]]
            every = [c for r in g for c in r["circles"]]
            lines.append(
                f"| {key[0]} m, {key[1].upper()}, {key[2]} | {len(g)} "
                f"| {np.mean([r['disc'] for r in g]):.2f} / {np.mean([r['ring'] for r in g]):.2f} "
                f"| {len(found)} | {sum(c['e'] > 1.0 for c in every)} "
                f"| {max((c['e'] for c in every), default=math.nan):.2f} "
                f"| {sum(c['e'] > 3 * c['s'] or abs(c['er']) > 3 * c['sr'] for c in every)} |"
            )
        lines.append("")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    sub = ap.add_subparsers(dest="command", required=True)
    p = sub.add_parser("measure")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--jobs", type=int, default=1)
    p.add_argument("--seeds", type=int, default=8)
    p = sub.add_parser("table")
    p.add_argument("files", type=Path, nargs="+")
    a = ap.parse_args()
    if a.command == "table":
        print(table(a.files))
        return 0
    tasks = [
        (profile, distance, k, marked, a.seeds)
        for profile in ("study", "measured")
        for distance in (0.5, 0.7)
        for k in range(len(SHOTS))
        for marked in (True, False)
    ]
    with ProcessPoolExecutor(a.jobs) as pool:
        rows = [row for part in pool.map(rows_of, tasks) for row in part]
    a.out.write_text(json.dumps(rows), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
