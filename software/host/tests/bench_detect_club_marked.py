"""The ball observations of the detector with the club head in the frame, for a marked and for a
plain ball (issue #327; not a test: run it by hand).

    uv run python tests/bench_detect_club_marked.py render --work FOLDER [--jobs N]
    uv run python tests/bench_detect_club_marked.py measure --work FOLDER --out FILE [--jobs N]
    uv run python tests/bench_detect_club_marked.py table --out FILE [FILE ...]

``render`` writes the sessions (full size). Each scene has 4 sessions with the same shots, the
same flashes and the same noise seeds. Only the ball (marked or plain) and the club head (in the
frame or not) are different:

- ``placed-cover`` and ``placed-late``: the first shots of ``spin-placed`` (profile ``measured``)
  with the club head; the first flash 20 us to 700 us (the window of ``club-cover``) and 450 us
  to 650 us after the impact.
- ``cover``: the first shots of ``club-cover`` (profiles ``study`` and ``measured``), as it is and
  with a marked ball.
- ``two``: the first shots of ``two-images`` (profile ``study-7``: the example of fault 2 of
  issue #244), as it is and with a marked ball.

The marked ball has the pattern ``a1`` with the placement error of ``spin-placed``. A session
without the club head keeps the contact phase of the shot, thus the ball images are at the same
places.

``measure`` runs the detector on each frame with the context of the pipeline and compares the
ball observations with ``truth.json``. A true ball image is found if an observation is within
0.25 x ``r`` of its centre. For a ball image that is not found, the script names the step of the
detector that loses it (vision-design.md section 7.3): it runs the detector with a trace of the
regions, of the circles and of the refinements. ``table`` writes the tables in Markdown.

Only the ball images that are wholly inside the frame count. A moving image nearer than 0.8 x ``r``
(0.4 ball diameters, the smallest step of step 12) to the ball at rest is in its own column.
The part of the image that the club head covers comes from ``truth.json`` (``objects.club``).
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import math
import sys
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

import numpy as np

from flopshot.analysis import record_input
from flopshot.analysis.detect import classic, shading
from flopshot.analysis.detect import regions as regions_module
from flopshot.blasthreads import one_blas_thread
from flopshot.storage.reader import read_session, read_shot
from flopshot.synth.calibration import SyntheticCalibrationProvider
from flopshot.synth.parallel import RenderPool
from flopshot.synth.session import write_session
from flopshot.synth.sets import build
from flopshot.synth.sets import plan as plans

#: A true ball image is found if an observation is within this part of its radius.
FOUND_FRACTION = 0.25
#: scene: (set, profile, the window of the first flash after the impact or None for the set's).
SCENES: dict[str, tuple[str, str, tuple[float, float | None] | None]] = {
    "placed-cover": ("spin-placed", "measured", plans.COVER_WINDOW_US),
    "placed-late": ("spin-placed", "measured", (450.0, 650.0)),
    "cover-study": ("club-cover", "study", None),
    "cover-measured": ("club-cover", "measured", None),
    "two-study-7": ("two-images", "study-7", None),
}
BALLS = ("marked", "plain")
CLUBS = ("club", "none")


def session_specs(scene: str, distance_m: float, count: int) -> dict[tuple[str, str], Any]:
    """The 4 ``SessionSpec`` of a scene: (ball, club) to the specification."""
    set_name, profile, window = SCENES[scene]
    plan = plans.plan_set(set_name, "full", count=count)[0]
    plan = dataclasses.replace(plan, objects="club")
    if window is not None:
        plan = dataclasses.replace(plan, window_us=window)
    seed = build.session_seed(set_name, profile, distance_m, 0)
    out = {}
    for ball in BALLS:
        p = dataclasses.replace(
            plan,
            marked=plans.SPIN_PATTERN if ball == "marked" else None,
            placement_deg=plans.SPIN_PLACEMENT_DEG if ball == "marked" else 0.0,
            ball_seed=plans.SPIN_BALL_SEED,
        )
        spec = build.session_spec(
            set_name, p, profile=profile, distance_m=distance_m, scale=1.0, seed=seed
        )
        out[ball, "club"] = spec
        # The same shots without the club head: the only extra object of the scene.
        items = []
        for item in spec.items:
            truth = {k: v for k, v in item.objects_truth.items() if k != "club"}
            items.append(dataclasses.replace(item, extra=(), objects_truth=truth))
        out[ball, "none"] = dataclasses.replace(spec, items=tuple(items))
    return out


def session_root(work: Path, scene: str, distance_m: float, ball: str, club: str) -> Path:
    return work / scene / f"{distance_m:.1f}m" / f"{ball}-{club}"


def render(work: Path, scenes: list[str], distances: list[float], count: int, jobs: int) -> None:
    with RenderPool(jobs) as pool:
        for scene in scenes:
            for d in distances:
                with one_blas_thread():
                    specs = session_specs(scene, d, count)
                for (ball, club), spec in specs.items():
                    root = session_root(work, scene, d, ball, club)
                    if list(root.glob("*/session.json")):
                        continue
                    root.mkdir(parents=True, exist_ok=True)
                    write_session(spec, root, pool=pool)
                    print(root, flush=True)


# --- the trace of the detector ------------------------------------------------------------------


class Trace:
    """The circles and the refinements of one ``detect`` call. It wraps the functions of the
    detector while the call runs; the result of the detector does not change."""

    def __init__(self) -> None:
        #: The circles that go to step 6a: (x, y, r, the step).
        self.circles: list[tuple[float, float, float, str]] = []
        #: The refinements: (start circle, the result of ``shading.refine_circle`` or None).
        self.refined: list[tuple[tuple[float, float, float], Any]] = []

    def detect(self, image: np.ndarray, context: Any) -> Any:
        edge, search, refine = classic._edge_circle, classic._circle_search, shading.refine_circle

        def edge_circle(*args: Any) -> Any:
            out = edge(*args)
            if out is not None:
                fits = [out.fit, *([] if out.other is None else [out.other[1]])]
                self.circles += [(f.x, f.y, f.r, "5") for f in fits]
            return out

        def circle_search(*args: Any) -> Any:
            out = search(*args)
            self.circles += [(f.x, f.y, f.r, "10") for f, _ in out]
            return out

        def refine_circle(img: np.ndarray, x: float, y: float, r: float, **kw: Any) -> Any:
            out = refine(img, x, y, r, **kw)
            self.refined.append(((x, y, r), out))
            return out

        classic._edge_circle, classic._circle_search = edge_circle, circle_search  # type: ignore[assignment]
        shading.refine_circle = refine_circle  # type: ignore[assignment]
        try:
            return classic.ClassicDetector().detect(image, context)
        finally:
            classic._edge_circle, classic._circle_search = edge, search
            shading.refine_circle = refine


def _near(x: float, y: float, t: dict[str, Any]) -> bool:
    return math.hypot(x - t["x"], y - t["y"]) <= FOUND_FRACTION * t["r"]


def lost_in_step_13(image: np.ndarray, context: Any, t: dict[str, Any]) -> str:
    """Why step 13 (detector 1.10.0) does not give the ball image ``t``."""
    from flopshot.analysis.detect import clublight

    search = regions_module.find_regions(image, context)
    assert search.labels is not None
    edges = clublight.edge_pixels(image, search.labels != 0)
    found = clublight.circle_candidates(
        edges, image.shape, context.ball_r_min_px, context.ball_r_max_px
    )
    near = [c for c in found if _near(c.x, c.y, t) and c.arc >= clublight.ARC_MIN]
    if not near:
        return "13 no circle"
    level = search.background_level
    balls = [clublight.refine(image, search.labels, c, level, context.camera_model) for c in near]
    return "13 few pixels of the ball" if not any(balls) else "13 gate"


def lost_step(image: np.ndarray, context: Any, trace: Trace, t: dict[str, Any]) -> tuple[str, str]:
    """The step of detector 1.9.0 (steps 1 to 12) that loses the true ball image ``t`` and a
    detail."""
    search = regions_module.find_regions(image, context)
    raw = regions_module.find_regions(image, context, split_large=False)
    assert search.labels is not None and raw.labels is not None
    h, w = image.shape
    yy, xx = np.mgrid[0:h, 0:w]
    disc = (xx - t["x"]) ** 2 + (yy - t["y"]) ** 2 <= (0.95 * t["r"]) ** 2
    labels, first = search.labels[disc], raw.labels[disc]
    kept = {r.label: r for r in search.regions}
    in_kept = np.isin(labels, list(kept))
    dark = first == 0
    smooth = (first != 0) & (labels == 0)
    lost = (labels != 0) & ~in_kept
    shares = {
        "dark": float(dark.mean()),
        "kept": float(in_kept.mean()),
        "smooth": float(smooth.mean()),
        "lost": float(lost.mean()),
    }
    what = max(shares, key=lambda k: shares[k])
    ball = math.pi * t["r"] ** 2
    if what == "dark":
        return "2 below the threshold", ""
    if what == "smooth":
        return "3a background (opening)", ""
    if what == "lost":
        values, counts = np.unique(labels[lost], return_counts=True)
        label = int(values[np.argmax(counts)])
        # The connected part of the lost pixels at the ball.
        import cv2

        _, parts = cv2.connectedComponents((search.labels == label).astype(np.uint8))
        v, c = np.unique(parts[disc & (parts > 0)], return_counts=True)
        area = np.count_nonzero(parts == int(v[np.argmax(c)]))
        size = "too large" if area > 2.0 * ball else "too small"
        return f"3a piece {size}", f"{area / ball:.1f} ball images"
    values, counts = np.unique(labels[in_kept], return_counts=True)
    region = kept[int(values[np.argmax(counts)])]
    detail = f"region {region.area_px / ball:.1f} ball images"
    if not any(_near(x, y, t) for x, y, _, _ in trace.circles):
        return "4 to 6, 10 no circle", detail
    tried = [(s, c) for s, c in trace.refined if _near(s[0], s[1], t)]
    if not tried:
        return "10 circle not refined", detail
    start, c = min(tried, key=lambda sc: math.hypot(sc[0][0] - t["x"], sc[0][1] - t["y"]))
    if c is None:
        return "6a no result", detail
    limit = shading.MAX_SHIFT_FRACTION * start[2]
    if math.hypot(c.x - start[0], c.y - start[1]) > limit or abs(c.r - start[2]) > limit:
        return "6a shift", detail
    if not context.ball_r_min_px <= c.r <= context.ball_r_max_px:
        return "6a radius range", detail
    if c.fit_ratio > classic.FIT_RATIO_MAX:
        return "6a fit ratio", f"{detail}, fit ratio {c.fit_ratio:.1f}"
    return "10 to 12 after 6a", detail


# --- the measurement ----------------------------------------------------------------------------


def contexts(folder: Path) -> list[tuple[str, str, np.ndarray, Any, dict[str, Any]]]:
    """(record, camera, image, context of the pipeline, truth) of each frame of a session."""
    from flopshot.analysis import pipeline

    session = read_session(folder)
    provider = SyntheticCalibrationProvider()
    out = []

    class Keep(classic.ClassicDetector):
        """Keeps the image and the context of each frame."""

        def __init__(self) -> None:
            self.frames: list[tuple[np.ndarray, Any]] = []

        def detect(self, image: np.ndarray, context: Any) -> Any:
            self.frames.append((image, context))
            return self._result(context, "dark", (), (), 0.0)

    for ref in session.records:
        record = read_shot(ref.path, load_images=True)
        keep = Keep()
        pipeline.analyse_record(record_input(session, ref.path, record, provider), detector=keep)
        truth = json.loads((ref.path / "truth.json").read_text(encoding="utf-8"))
        out += [(ref.path.name, ctx.camera, img, ctx, truth) for img, ctx in keep.frames]
    return out


def true_images(truth: dict[str, Any], cam: str, shape: tuple[int, ...]) -> list[dict[str, Any]]:
    """The true ball images of a camera that are wholly inside the frame: the ball at rest (one
    image of all its flashes) and each moving image, with the part that the club covers and the
    distance to the nearest other ball image (in ball radii)."""
    club = truth["objects"].get("club")
    covered = {}
    if club is not None:
        covered = {f["flash"]: f["cameras"][cam]["ball_covered"] for f in club["flashes"]}
    images: list[dict[str, Any]] = []
    for f in truth["flashes"]:
        c = f["cameras"][cam]
        if f["at_rest"] and images and images[0]["rest"]:
            continue
        item = {"x": c["x"], "y": c["y"], "r": c["r"], "rest": bool(f["at_rest"])}
        item |= {"flash": f["flash"], "covered": float(covered.get(f["flash"], 0.0))}
        images.append(item)
    h, w = shape[:2]
    out = []
    for i, t in enumerate(images):
        others = [o for j, o in enumerate(images) if j != i]
        t["on_rest"] = not t["rest"] and any(
            o["rest"] and math.hypot(o["x"] - t["x"], o["y"] - t["y"]) < 0.8 * t["r"]
            for o in others
        )
        t["near"] = min(
            (math.hypot(o["x"] - t["x"], o["y"] - t["y"]) / t["r"] for o in others), default=99.0
        )
        x, y, r = t["x"], t["y"], t["r"]
        if x - r >= -0.5 and x + r <= w - 0.5 and y - r >= -0.5 and y + r <= h - 0.5:
            out.append(t)
    return out


def measure_session(task: tuple[str, str, str, str, str]) -> list[dict[str, Any]]:
    """The rows of one session: one for each true ball image, and one for each observation that
    is at no true ball image (``kind`` ``false``)."""
    scene, distance, ball, club, folder = task
    rows: list[dict[str, Any]] = []
    with one_blas_thread():
        for record, cam, image, ctx, truth in contexts(Path(folder)):
            trace = Trace()
            det = trace.detect(image, ctx)
            base = {"scene": scene, "distance": distance, "ball": ball, "club": club}
            base |= {"record": record, "camera": cam}
            images = true_images(truth, cam, image.shape)
            used = set()
            for t in images:
                row = {**base, **t, "kind": "rest" if t["rest"] else "moving"}
                near = [
                    (math.hypot(b.x - t["x"], b.y - t["y"]), i) for i, b in enumerate(det.balls)
                ]
                near = [n for n in near if n[0] <= FOUND_FRACTION * t["r"] and n[1] not in used]
                if near:
                    e, i = min(near)
                    used.add(i)
                    b = det.balls[i]
                    row |= {"found": True, "error": e, "r_error": b.r - t["r"]}
                    row |= {"sigma": b.centre_sigma_px, "refined": b.refined, "merged": b.merged}
                    row |= {"confidence": b.confidence, "in_club_box": _in_club_box(b, det.clubs)}
                else:
                    step, detail = lost_step(image, ctx, trace, t)
                    row |= {"found": False, "step": step, "detail": detail}
                    if hasattr(classic, "balls_in_club_light") and club == "club":
                        row["step"] = lost_in_step_13(image, ctx, t)
                rows.append(row)
            for i, b in enumerate(det.balls):
                if i not in used and not any(_near(b.x, b.y, t) for t in all_images(truth, cam)):
                    item = {
                        "kind": "false",
                        "x": b.x,
                        "y": b.y,
                        "r": b.r,
                        "sigma": b.centre_sigma_px,
                    }
                    rows.append({**base, **item, "merged": b.merged, "refined": b.refined})
            rows.append(
                {**base, "kind": "frame", "clubs": sum(c.confidence >= 0.3 for c in det.clubs)}
            )
    return rows


def all_images(truth: dict[str, Any], cam: str) -> list[dict[str, Any]]:
    """The true ball images of a camera, also the ones that the frame cuts."""
    cams = [f["cameras"][cam] for f in truth["flashes"]]
    return [c for c in cams if c["visible"] and c["x"] is not None]


def _in_club_box(b: Any, clubs: Any) -> bool:
    """A club observation that the club step uses covers a part of the circle."""
    for c in clubs:
        dx = max(c.box_x_min - b.x, 0.0, b.x - c.box_x_max)
        dy = max(c.box_y_min - b.y, 0.0, b.y - c.box_y_max)
        if c.confidence >= 0.3 and dx * dx + dy * dy < b.r * b.r:
            return True
    return False


def measure(work: Path, out: Path, jobs: int) -> None:
    tasks = []
    for path in sorted(work.glob("*/*/*/*/session.json")):
        scene, distance, name = path.parts[-5], path.parts[-4], path.parts[-3]
        ball, club = name.split("-")
        tasks.append((scene, distance, ball, club, str(path.parent)))
    with ProcessPoolExecutor(jobs) as pool:
        rows = [row for part in pool.map(measure_session, tasks) for row in part]
    data = {"detector": classic.DETECTOR_VERSION, "rows": rows}
    out.write_text(json.dumps(data, indent=0), encoding="utf-8")


# --- the tables ---------------------------------------------------------------------------------


def table(files: list[Path]) -> str:
    lines: list[str] = []
    for path in files:
        data = json.loads(path.read_text(encoding="utf-8"))
        rows = data["rows"]
        groups: dict[tuple[str, str, str, str], list[dict[str, Any]]] = defaultdict(list)
        for r in rows:
            groups[r["scene"], r["distance"], r["club"], r["ball"]].append(r)
        lines += ["", f"Detector {data['detector']} ({path.name})", ""]
        lines.append(
            "| Scene | Distance | Club head | Ball | At rest: found | Moving: found "
            "| Moving, on the ball at rest: found "
            "| Error median / largest (px) | More than 3 sigma | False | In a club box "
            "| The step that loses a ball image (at rest; moving; on the ball at rest) |"
        )
        lines.append("|" + " --- |" * 12)
        for key in sorted(groups):
            g = groups[key]
            cells = []
            steps = []
            for kind in ("rest", "moving", "on_rest"):
                k = [r for r in g if r["kind"] in ("rest", "moving")]
                k = [r for r in k if ("on_rest" if r["on_rest"] else r["kind"]) == kind]
                cells.append(f"{sum(r['found'] for r in k)} of {len(k)}")
                count = Counter(r["step"] for r in k if not r["found"])
                steps.append(", ".join(f"{s}: {n}" for s, n in count.most_common()) or "-")
            hit = [r for r in g if r.get("found")]
            err = [r["error"] for r in hit] or [math.nan]
            wide = sum(r["error"] > 3.0 * r["sigma"] for r in hit)
            false = sum(r["kind"] == "false" for r in g)
            box = sum(r["in_club_box"] for r in hit)
            scene, distance, club, ball = key
            lines.append(
                f"| {scene} | {distance} | {'yes' if club == 'club' else 'no'} | {ball} "
                f"| {cells[0]} | {cells[1]} | {cells[2]} "
                f"| {np.median(err):.2f} / {max(err):.2f} | {wide} "
                f"| {false} | {box} | {'; '.join(steps)} |"
            )
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    sub = ap.add_subparsers(dest="command", required=True)
    p = sub.add_parser("render")
    p.add_argument("--work", type=Path, required=True)
    p.add_argument("--jobs", type=int, default=1)
    p.add_argument("--count", type=int, default=8)
    p.add_argument("--scene", default=",".join(SCENES))
    p.add_argument("--distance", default="0.5,0.7")
    p = sub.add_parser("measure")
    p.add_argument("--work", type=Path, required=True)
    p.add_argument("--jobs", type=int, default=1)
    p.add_argument("--out", type=Path, required=True)
    p = sub.add_parser("table")
    p.add_argument("--out", type=Path, required=True, nargs="+")
    a = ap.parse_args()
    if a.command == "render":
        distances = [float(x) for x in a.distance.split(",")]
        render(a.work, a.scene.split(","), distances, a.count, a.jobs)
    elif a.command == "measure":
        measure(a.work, a.out, a.jobs)
    else:
        print(table(a.out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
