"""How frequently the detector gives the circle of step 5 without a refinement (``refined`` false),
and how wrong it is (issue #319; not a test: run it by hand).

    uv run python tests/bench_detect_step5.py measure --work FOLDER --out FILE [--jobs N]
    uv run python tests/bench_detect_step5.py table FILE [FILE ...]

``measure`` runs ``detect()`` on each frame of the sessions below the folder (the work folder of a
benchmark), with the context of the pipeline, and compares each ball observation with the nearest
true ball image of ``truth.json`` (within 0.5 x its radius; else the observation is ``false``).
``table`` writes the counts and the errors for each group in Markdown: the profile, the distance,
the club head in the scene, the ball at rest or a moving image, saturated
(``SATURATED_FIT_FRACTION``
or more of the disc at 255) or not, refined or not. The error divided by the uncertainty: ``z`` of
the centre is the distance / ``centre_sigma_px`` / sqrt(2) (its RMS is 1 for a correct uncertainty
of ``x`` and of ``y``), ``z`` of the radius is the error / ``r_sigma_px``; "above 3" is the distance
or the radius error above 3 x its uncertainty.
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

import numpy as np

from flopshot.analysis import pipeline, record_input
from flopshot.analysis.detect import classic
from flopshot.blasthreads import one_blas_thread
from flopshot.storage.reader import read_session, read_shot
from flopshot.synth.calibration import SyntheticCalibrationProvider

MATCH_FRACTION = 0.5


class _Keep(classic.ClassicDetector):
    """Keeps the image and the context of each frame."""

    def __init__(self) -> None:
        self.frames: list[tuple[np.ndarray, Any]] = []

    def detect(self, image: np.ndarray, context: Any) -> Any:
        self.frames.append((image, context))
        return self._result(context, "dark", (), (), 0.0)


def measure_session(folder: str) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    images = {"rest": 0, "moving": 0}
    session = read_session(Path(folder))
    provider = SyntheticCalibrationProvider()
    path = Path(folder)
    name = path.name.split("_", 2)[-1]
    with one_blas_thread():
        for ref in session.records:
            record = read_shot(ref.path, load_images=True)
            keep = _Keep()
            pipeline.analyse_record(
                record_input(session, ref.path, record, provider), detector=keep
            )
            truth = json.loads((ref.path / "truth.json").read_text(encoding="utf-8"))
            for image, context in keep.frames:
                h, w = image.shape
                true = []
                for f in truth["flashes"]:
                    c = f["cameras"][context.camera]
                    if not c["visible"] or (f["at_rest"] and true):
                        continue
                    x, y, r = c["x"], c["y"], c["r"]
                    inside = x - r >= -0.5 and y - r >= -0.5
                    inside = inside and x + r <= w - 0.5 and y + r <= h - 0.5
                    kind = "rest" if f["at_rest"] else "moving"
                    images[kind] += inside
                    true.append((x, y, r, kind))
                for b in classic.ClassicDetector().detect(image, context).balls:
                    x, y, r, kind = min(true, key=lambda t: math.hypot(b.x - t[0], b.y - t[1]))
                    e = math.hypot(b.x - x, b.y - y)
                    rows.append(
                        {
                            "session": name,
                            "record": ref.path.name,
                            "camera": context.camera,
                            "distance": f"{truth['geometry']['distance_m']:.1f}",
                            "club": "club" in truth["objects"],
                            "kind": kind if e <= MATCH_FRACTION * r else "false",
                            "refined": bool(b.refined),
                            "merged": bool(b.merged),
                            "saturated": float(b.saturated_fraction),
                            "arc": float(b.arc_deg),
                            "confidence": float(b.confidence),
                            "e": e,
                            "er": float(b.r - r),
                            "r": r,
                            "s": float(b.centre_sigma_px),
                            "sr": float(b.r_sigma_px),
                        }
                    )
    return {"images": images, "rows": rows}


def measure(work: Path, out: Path, jobs: int) -> None:
    folders = [str(p.parent) for p in sorted(work.rglob("session.json", recurse_symlinks=True))]
    with ProcessPoolExecutor(jobs) as pool:
        parts = list(pool.map(measure_session, folders))
    images = {k: sum(p["images"][k] for p in parts) for k in ("rest", "moving")}
    data = {"images": images, "rows": [r for p in parts for r in p["rows"]]}
    out.write_text(json.dumps(data), encoding="utf-8")


def _line(name: str, k: list[dict[str, Any]]) -> str:
    e, er, r, s, sr = (np.array([row[c] for row in k]) for c in ("e", "er", "r", "s", "sr"))
    a = np.abs(er)
    z, zr = e / s / math.sqrt(2.0), er / sr
    above = np.count_nonzero((e > 3.0 * s) | (a > 3.0 * sr))
    return (
        f"| {name} | {len(k)} | {np.median(e):.2f} / {np.percentile(e, 95):.2f} / {e.max():.2f} "
        f"| {np.median(e / r):.4f} / {np.percentile(e / r, 95):.4f} / {(e / r).max():.4f} "
        f"| {np.median(a):.2f} / {np.percentile(a, 95):.2f} / {a.max():.2f} "
        f"| {np.sqrt(np.mean(z**2)):.2f} / {np.sqrt(np.mean(zr**2)):.2f} "
        f"| {above} ({100.0 * above / len(k):.1f} %) |"
    )


def table(files: list[Path]) -> str:
    lines = []
    for path in files:
        data = json.loads(path.read_text(encoding="utf-8"))
        rows = data["rows"]
        lines += [f"### {path.name}: true images in the frame {data['images']}", ""]
        lines.append(
            "| Circles | Count | Centre error (px): median / 95 % / largest | Relative to r "
            "| Radius error (px) | RMS z centre / radius | Above 3 |"
        )
        lines.append("|" + " --- |" * 7)
        groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in rows:
            if row["kind"] == "false":
                groups[f"false, {'refined' if row['refined'] else 'step 5'}"].append(row)
                continue
            sat = "saturated" if row["saturated"] >= classic.SATURATED_FIT_FRACTION else "normal"
            what = "refined" if row["refined"] else "step 5"
            club = "club" if row["club"] else "no club"
            groups[f"{what}, {club}, {row['kind']}, {sat}"].append(row)
            if not row["refined"]:
                profile = "study-7" if "study-7" in row["session"] else row["session"][-8:]
                key = f"- {what}, {club}, {row['kind']}, {sat}, {profile}, {row['distance']} m"
                groups[key].append(row)
        lines += [_line(name, groups[name]) for name in sorted(groups) if groups[name]]
        lines.append("")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    sub = ap.add_subparsers(dest="command", required=True)
    p = sub.add_parser("measure")
    p.add_argument("--work", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--jobs", type=int, default=1)
    p = sub.add_parser("table")
    p.add_argument("files", type=Path, nargs="+")
    a = ap.parse_args()
    if a.command == "measure":
        measure(a.work, a.out, a.jobs)
    else:
        print(table(a.files))
    return 0


if __name__ == "__main__":
    sys.exit(main())
