"""The saturated stress set of the first detector of the analysis with a marked ball (issue #302).

Review 1 of pull request #297 measured the detector on a "saturated" stress set; its scripts are
not in the repository. This module makes the set again and runs the detector on it:

- the scenes of ``flopshot.synth.study.marking.fragment`` (the unit of the profile ``measured``,
  the shot frame with 2 flashes at rest and the moving images), with the electrons of the frame
  times ``--strobe`` (2.5: the strobe at 2.5 times, the saturated case of vision-design.md
  section 7.3);
- the pattern ``a1`` with the mark albedos 0.08, 0.3 and 0.5, the random orientations
  ``random-00`` to ``random-05`` of the seeds 7 and 8 (``fragment.random_rotations``), and the
  plain ball of each seed (``--plain``);
- the distances 0.5 m and 0.7 m, the cameras A and B: 144 frames of the marked ball.

The noise of a frame has the key of ``fragment.pattern_rows`` (seed, distance index, orientation
index), thus the three albedos of one orientation have the same noise.

For each ball image (the ball at rest, and each moving image that is fully inside the frame) a
row: found (the nearest circle within ``fragment.MATCH_FRACTION`` x r of the truth), the errors of
the centre and of the radius against the truth circle of the outline, the stated uncertainty,
``refined``, and the fit ratios of the refinements of step 6a that started near the ball (a
probe of ``shading.refine_circle``). For each frame one more row (``scene`` ``"frame"``): all the
circles of the detector, each with its nearest truth image. All the images are synthetic.

``--detector-file`` runs another ``classic.py`` (for example detector 1.6.1, the file of the commit
before the merge of pull request #297)::

    git show 68e75b8^1:software/host/src/flopshot/analysis/detect/classic.py > classic_161.py

The commands::

    python -m flopshot.synth.study.marking.stress run --out new.jsonl [--images <folder>]
    python -m flopshot.synth.study.marking.stress run --detector-file classic_161.py --out old.jsonl
    python -m flopshot.synth.study.marking.stress compare old.jsonl new.jsonl

``--images``: a folder for the exposed frames (written by the first run, read by the next runs:
the render is the long part). The file name has the strobe factor if it is not 2.5. ``compare``
prints the balls at rest that the first file found and the second did not (and the reverse), the
images whose centre error grows by more than 0.3 px, the largest centre error of a given circle,
and error / uncertainty for each scene. It compares only the nearest circle of each ball image,
thus it also prints each circle of the second file that matches no truth image inside the limit
(``circle_faults``: an extra circle of a ball image, a false circle, or a circle more than the
limit from its ball image), with the counts, and tells if the first file has the same circle.
"""

from __future__ import annotations

import importlib.util
import json
import math
import sys
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

STROBE_FACTOR = 2.5
SEEDS: tuple[int, ...] = (7, 8)
ORIENTATIONS = 6
PATTERN = "a1"
MARK_ALBEDOS: tuple[float, ...] = (0.08, 0.3, 0.5)
DISTANCES_M: tuple[float, ...] = (0.5, 0.7)
#: The albedo key of the plain ball.
PLAIN = "plain"
#: ``compare``: an error that grows by more than this is "worse" (the value of review 1).
WORSE_PX = 0.3
#: A refinement of the probe belongs to a ball image if it starts within this part of the radius.
PROBE_NEAR_FRACTION = 0.25
#: The ``scene`` of the row of all the circles of one frame (``frame_row``).
FRAME = "frame"
#: ``compare``: the limit of a given refined circle (vision-design.md section 7.3, step 7;
#: ``limit_px``).
LIMIT_PX = 1.0
#: ``compare``: a circle of the second file is "also in the first" if the first file has a
#: circle within this distance (px) in the same frame.
SAME_CIRCLE_PX = 0.5


@dataclass(frozen=True, slots=True)
class Frame:
    """One exposed frame of the set."""

    distance_m: float
    distance_index: int
    seed: int
    albedo: str  # the mark albedo as text, or ``PLAIN``
    orientation: int  # -1 for the plain ball
    camera: str


def _frame_name(f: Frame, strobe: float = STROBE_FACTOR) -> str:
    """The file name of a frame in the ``--images`` folder (without the extension). The name has
    the strobe factor if it is not ``STROBE_FACTOR``; thus the frames of the default set keep the
    names of the first version of this module, and a run with another ``--strobe`` does not read
    them."""
    name = f"{f.distance_m:g}_{f.albedo}_{f.seed}_{f.orientation}_{f.camera}"
    return name if strobe == STROBE_FACTOR else f"{name}_strobe{strobe:g}"


def load_detector(path: str | Path | None) -> Any:
    """The module ``classic`` of the detector: the installed one, or the file ``path`` (another
    version, imported beside the installed package)."""
    if path is None:
        from flopshot.analysis.detect import classic

        return classic
    name = "flopshot.analysis.detect._stress_classic"
    spec = importlib.util.spec_from_file_location(name, str(path))
    if spec is None or spec.loader is None:
        raise ValueError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


@contextmanager
def refine_probe() -> Iterator[list[tuple[float, float, float, float, float, float, float]]]:
    """Record each call of ``shading.refine_circle``: the start circle, the result circle and
    the fit ratio (nan if there is no result)."""
    from flopshot.analysis.detect import shading

    calls: list[tuple[float, float, float, float, float, float, float]] = []
    real = shading.refine_circle

    def probe(image, x, y, r, *args, **kwargs):  # type: ignore[no-untyped-def]
        out = real(image, x, y, r, *args, **kwargs)
        if out is None:
            calls.append((x, y, r, math.nan, math.nan, math.nan, math.nan))
        else:
            calls.append((x, y, r, out.x, out.y, out.r, out.fit_ratio))
        return out

    shading.refine_circle = probe
    try:
        yield calls
    finally:
        shading.refine_circle = real


def render(
    unit: Any,
    distance_index: int,
    seed: int,
    albedo: str,
    orientation: int,
    rot: Any,
    strobe: float = STROBE_FACTOR,
) -> dict[str, np.ndarray]:
    """The 8-bit frames of the two cameras of one shot of the set: the light of ``unit`` times
    ``strobe``, the noise keys of ``fragment`` (``[seed, distance_index, orientation]``, the
    plain ball ``fragment._PLAIN``). ``albedo``: the mark albedo as text, or ``PLAIN``; ``rot``:
    the orientation of the pattern (``None`` for the plain ball)."""
    from flopshot.synth.camera import CAMERAS
    from flopshot.synth.render import expose
    from flopshot.synth.study.marking import fragment as fr

    if rot is None or albedo == PLAIN:
        electrons = unit.shot_plain
        key = [seed, distance_index, fr._PLAIN]
    else:
        pat = fr.with_orientation(fr.make_pattern(PATTERN, float(albedo)), rot)
        electrons = fr.marked_shot(unit, pat)
        key = [seed, distance_index, orientation]
    out = {}
    for ci, cam in enumerate(CAMERAS):
        rng = np.random.default_rng([*key, 0, ci])
        out[cam] = expose(strobe * electrons[cam], unit.rig.sensor(cam), rng)
    return out


def shot(
    distance_m: float,
    seed: int,
    albedo: float | None,
    orientation: int,
    strobe: float = STROBE_FACTOR,
) -> tuple[Any, dict[str, np.ndarray]]:
    """One shot of the set (``DISTANCES_M``, ``ORIENTATIONS``): the unit (with the truth) and
    the frames of the two cameras with the strobe factor ``strobe``. ``albedo`` ``None``: the
    plain ball."""
    from flopshot.synth.study.marking import fragment as fr

    unit = fr.make_unit(distance_m)
    di = DISTANCES_M.index(distance_m)
    if albedo is None:
        return unit, render(unit, di, seed, PLAIN, -1, None, strobe)
    rots = fr.random_rotations(np.random.default_rng([int(seed), 1]), ORIENTATIONS)
    return unit, render(unit, di, seed, f"{albedo:g}", orientation, rots[orientation], strobe)


def frames(
    seeds: Sequence[int],
    orientations: int,
    albedos: Sequence[float],
    distances: Sequence[float],
    strobe: float,
    plain: bool,
    images: Path | None,
    log: Callable[[str], None] | None = None,
) -> Iterator[tuple[Frame, Any, np.ndarray]]:
    """The frames of the set: (frame, unit, image). The unit has the truth. With ``images``, a
    frame that is in the folder is read, and a new frame is written there."""
    from flopshot.synth.camera import CAMERAS
    from flopshot.synth.study.marking import fragment as fr

    for di, d in enumerate(distances):
        unit = fr.make_unit(d)
        for seed in seeds:
            rots = fr.random_rotations(np.random.default_rng([int(seed), 1]), orientations)
            items: list[tuple[str, int, Any]] = []
            if plain:
                items.append((PLAIN, -1, None))
            for albedo in albedos:
                items.extend((f"{albedo:g}", oi, rot) for oi, rot in enumerate(rots))
            for albedo_text, oi, rot in items:
                todo = [
                    (ci, cam, Frame(d, di, int(seed), albedo_text, oi, cam))
                    for ci, cam in enumerate(CAMERAS)
                ]
                done: dict[str, np.ndarray] = {}
                if images is not None:
                    for _, cam, f in todo:
                        p = images / f"{_frame_name(f, strobe)}.npy"
                        if p.exists():
                            done[cam] = np.load(p)
                if len(done) < len(todo):
                    made = render(unit, di, int(seed), albedo_text, oi, rot, strobe)
                    for _, cam, f in todo:
                        done[cam] = made[cam]
                        if images is not None:
                            images.mkdir(parents=True, exist_ok=True)
                            np.save(images / f"{_frame_name(f, strobe)}.npy", made[cam])
                for _, cam, f in todo:
                    yield f, unit, done[cam]
            if log is not None:
                log(f"{d:g} m seed {seed}")


def detect_rows(classic: Any, frame: Frame, unit: Any, image: np.ndarray) -> list[dict[str, Any]]:
    """The rows of one frame: one for the ball at rest and one for each moving image that is
    fully inside the frame."""
    from flopshot.synth.study.marking import fragment as fr

    context = fr.classic_context(unit, frame.camera)
    with refine_probe() as calls:
        det = classic.ClassicDetector().detect(image, context)
    balls = list(det.balls)
    targets = [("rest", -1, unit.truth.at_rest_images[frame.camera])]
    targets += [("flight", k, p) for k, p in unit.flight_images(frame.camera)]
    rows = []
    for scene, k, p in targets:
        r = p.outline_r_px
        dists = [math.dist((b.x, b.y), (p.outline_x_px, p.outline_y_px)) for b in balls]
        near = [
            c[6]
            for c in calls
            if math.dist((c[0], c[1]), (p.outline_x_px, p.outline_y_px)) <= PROBE_NEAR_FRACTION * r
        ]
        row: dict[str, Any] = {
            "version": classic.DETECTOR_VERSION,
            "distance_m": frame.distance_m,
            "seed": frame.seed,
            "albedo": frame.albedo,
            "orientation": frame.orientation,
            "camera": frame.camera,
            "scene": scene,
            "image": k,
            "r_true_px": r,
            "found": False,
            "fit_ratios": [None if math.isnan(v) else round(v, 4) for v in near],
        }
        if dists:
            i = int(np.argmin(dists))
            if dists[i] <= fr.MATCH_FRACTION * r:
                b = balls[i]
                row.update(
                    found=True,
                    centre_err_px=dists[i],
                    dx_px=b.x - p.outline_x_px,
                    dy_px=b.y - p.outline_y_px,
                    radius_err_px=b.r - r,
                    centre_sigma_px=b.centre_sigma_px,
                    r_sigma_px=b.r_sigma_px,
                    refined=bool(b.refined),
                    saturated_fraction=b.saturated_fraction,
                    merged=bool(b.merged),
                )
        rows.append(row)
    rows.append(frame_row(classic, frame, unit, balls))
    return rows


def frame_row(classic: Any, frame: Frame, unit: Any, balls: Sequence[Any]) -> dict[str, Any]:
    """The row of all the circles of one frame (``scene`` ``FRAME``): for each circle the nearest
    truth image (the ball at rest or a moving image, also an image that the frame cuts) and the
    distance of the centres. ``compare`` finds the extra and the false circles with it."""
    truths = [("rest", -1, unit.truth.at_rest_images[frame.camera])]
    truths += [("flight", k, f.images[frame.camera]) for k, f in enumerate(unit.truth.moving())]
    circles = []
    for b in balls:
        dists = [math.dist((b.x, b.y), (p.outline_x_px, p.outline_y_px)) for _, _, p in truths]
        i = int(np.argmin(dists))
        scene, k, p = truths[i]
        circles.append(
            {
                "x": b.x,
                "y": b.y,
                "r": b.r,
                "centre_sigma_px": b.centre_sigma_px,
                "refined": bool(b.refined),
                "merged": bool(b.merged),
                "saturated_fraction": b.saturated_fraction,
                "truth_scene": scene,
                "truth_image": k,
                "truth_r_px": p.outline_r_px,
                "centre_err_px": float(dists[i]),
                "radius_err_px": b.r - p.outline_r_px,
            }
        )
    return {
        "version": classic.DETECTOR_VERSION,
        "distance_m": frame.distance_m,
        "seed": frame.seed,
        "albedo": frame.albedo,
        "orientation": frame.orientation,
        "camera": frame.camera,
        "scene": FRAME,
        "image": -1,
        "circles": circles,
    }


def run(
    out: Path,
    *,
    detector_file: str | None = None,
    seeds: Sequence[int] = SEEDS,
    orientations: int = ORIENTATIONS,
    albedos: Sequence[float] = MARK_ALBEDOS,
    distances: Sequence[float] = DISTANCES_M,
    strobe: float = STROBE_FACTOR,
    plain: bool = True,
    images: Path | None = None,
    log: Callable[[str], None] | None = None,
) -> int:
    """Run the detector on the set and write one JSON row for each ball image into ``out``.
    Returns the number of rows."""
    classic = load_detector(detector_file)
    count = 0
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8") as fh:
        for frame, unit, image in frames(
            seeds, orientations, albedos, distances, strobe, plain, images, log
        ):
            for row in detect_rows(classic, frame, unit, image):
                fh.write(json.dumps(row) + "\n")
                count += 1
    return count


def read_rows(path: Path) -> list[dict[str, Any]]:
    with open(path, encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def row_key(row: dict[str, Any]) -> tuple[Any, ...]:
    return (
        row["distance_m"],
        row["albedo"],
        row["seed"],
        row["orientation"],
        row["camera"],
        row["scene"],
        row["image"],
    )


def _name(key: tuple[Any, ...]) -> str:
    d, albedo, seed, oi, cam, scene, image = key
    where = scene if image < 0 else f"{scene} {image}"
    return f"{d:g} m {albedo} seed {seed} random-{oi:02d} camera {cam.upper()} {where}"


def _describe(row: dict[str, Any] | None) -> str:
    if row is None or not row["found"]:
        ratios = "" if row is None else f", fit ratios {row['fit_ratios']}"
        return f"not found{ratios}"
    kind = "refined" if row["refined"] else "step 5"
    return (
        f"{row['centre_err_px']:.3f} px ({kind}, sigma {row['centre_sigma_px']:.3f}, "
        f"fit ratios {row['fit_ratios']})"
    )


def limit_px(circle: dict[str, Any]) -> float:
    """The limit of the centre error of a given circle (vision-design.md section 7.3, step 7):
    ``LIMIT_PX``, and ``classic.SATURATED_STEP5_LIMIT_FRACTION`` x r for the circle of step 5 of
    a saturated ball (``classic.SATURATED_FIT_FRACTION``). The circle of step 5 of a ball that is
    not saturated has no stated limit; it gets ``LIMIT_PX`` here."""
    from flopshot.analysis.detect.classic import (
        SATURATED_FIT_FRACTION,
        SATURATED_STEP5_LIMIT_FRACTION,
    )

    if not circle["refined"] and circle["saturated_fraction"] >= SATURATED_FIT_FRACTION:
        return SATURATED_STEP5_LIMIT_FRACTION * circle["r"]
    return LIMIT_PX


def circle_faults(
    frame: dict[str, Any],
) -> list[tuple[str, dict[str, Any]]]:
    """The circles of one ``frame_row`` that match no truth image inside the limit: ("extra",
    circle) if another circle of the frame is nearer to its nearest truth image (a second circle
    of one ball image), else ("false", circle) if it is more than ``fragment.MATCH_FRACTION`` x r
    from each truth image, else ("limit", circle) if it is more than ``limit_px`` from its truth
    image."""
    from flopshot.synth.study.marking import fragment as fr

    best: dict[tuple[str, int], float] = {}
    for c in frame["circles"]:
        k = (c["truth_scene"], c["truth_image"])
        best[k] = min(best.get(k, math.inf), c["centre_err_px"])
    out = []
    for c in frame["circles"]:
        k = (c["truth_scene"], c["truth_image"])
        if c["centre_err_px"] > best[k]:
            out.append(("extra", c))
        elif c["centre_err_px"] > fr.MATCH_FRACTION * c["truth_r_px"]:
            out.append(("false", c))
        elif c["centre_err_px"] > limit_px(c):
            out.append(("limit", c))
    return out


def _describe_circle(c: dict[str, Any]) -> str:
    image = c["truth_scene"] if c["truth_image"] < 0 else f"{c['truth_scene']} {c['truth_image']}"
    kind = "refined" if c["refined"] else "step 5"
    return (
        f"({c['x']:.1f}, {c['y']:.1f}) r {c['r']:.1f}: {c['centre_err_px']:.3f} px from {image} "
        f"(radius {c['radius_err_px']:+.2f} px), sigma {c['centre_sigma_px']:.3f}, {kind}"
        f"{', merged' if c['merged'] else ''}, saturated {c['saturated_fraction']:.2f}"
    )


def _frames(rows: list[dict[str, Any]]) -> dict[tuple[Any, ...], dict[str, Any]]:
    return {row_key(r)[:5]: r for r in rows if r["scene"] == FRAME}


def compare_circles(
    old_rows: list[dict[str, Any]],
    new_rows: list[dict[str, Any]],
    print_: Callable[[str], None] = print,
) -> dict[str, int]:
    """Print the circles of the second run that match no truth image inside the limit
    (``circle_faults``), and for each one if the first run has the same circle. Returns the
    counts (the keys ``circles``, ``extra``, ``false``, ``limit`` and the same with ``_new`` for
    the circles that the first run does not have)."""
    old_frames, new_frames = _frames(old_rows), _frames(new_rows)
    counts = dict.fromkeys(
        ("circles", "extra", "false", "limit", "extra_new", "false_new", "limit_new"), 0
    )
    if not new_frames:
        print_("circles that match no truth image: not recorded in the second file")
        return counts
    lines = []
    for key in sorted(new_frames, key=lambda k: (k[0], str(k[1]), k[2:])):
        frame = new_frames[key]
        counts["circles"] += len(frame["circles"])
        before = old_frames.get(key, {}).get("circles")
        for what, c in circle_faults(frame):
            counts[what] += 1
            if before is None:
                also = "not recorded in the first file"
            elif any(
                math.dist((c["x"], c["y"]), (o["x"], o["y"])) <= SAME_CIRCLE_PX for o in before
            ):
                also = "also in the first"
            else:
                also = "NOT in the first"
                counts[f"{what}_new"] += 1
            d, albedo, seed, oi, cam = key
            lines.append(
                f"  {what} {d:g} m {albedo} seed {seed} random-{oi:02d} camera {cam.upper()}: "
                f"{_describe_circle(c)}; {also}"
            )
    print_(
        f"circles of the second that match no truth image inside the limit: "
        f"{counts['extra'] + counts['false'] + counts['limit']} of {counts['circles']} "
        f"(extra {counts['extra']}, false {counts['false']}, more than the limit "
        f"{counts['limit']}); not in the first: extra {counts['extra_new']}, false "
        f"{counts['false_new']}, more than the limit {counts['limit_new']}"
    )
    for line in lines:
        print_(line)
    return counts


def compare(old_path: Path, new_path: Path, print_: Callable[[str], None] = print) -> None:
    """Print the comparison of two runs (see the module text)."""
    old_rows, new_rows = read_rows(old_path), read_rows(new_path)
    old = {row_key(r): r for r in old_rows if r["scene"] != FRAME}
    new = {row_key(r): r for r in new_rows if r["scene"] != FRAME}
    vo = next(iter(old.values()))["version"] if old else "?"
    vn = next(iter(new.values()))["version"] if new else "?"
    print_(f"first: {old_path} (detector {vo}); second: {new_path} (detector {vn})")
    keys = sorted(set(old) | set(new), key=lambda k: (k[5], k[0], str(k[1]), k[2:]))
    lost = [k for k in keys if old.get(k, {}).get("found") and not new.get(k, {}).get("found")]
    gained = [k for k in keys if new.get(k, {}).get("found") and not old.get(k, {}).get("found")]
    worse = [
        k
        for k in keys
        if old.get(k, {}).get("found")
        and new.get(k, {}).get("found")
        and new[k]["centre_err_px"] - old[k]["centre_err_px"] > WORSE_PX
    ]
    for title, group in (
        ("found by the first, not by the second", lost),
        ("found by the second, not by the first", gained),
        (f"centre error larger by more than {WORSE_PX} px", worse),
    ):
        print_(f"{title}: {len(group)} ({sum(1 for k in group if k[5] == 'rest')} at rest)")
        for k in group:
            print_(f"  {_name(k)}: {_describe(old.get(k))} -> {_describe(new.get(k))}")
    for label, rows in (("first", old), ("second", new)):
        print_(f"{label}:")
        for scene in ("rest", "flight"):
            for d in sorted({k[0] for k in rows}):
                for marked in (False, True):
                    group = [
                        r
                        for k, r in rows.items()
                        if k[5] == scene and k[0] == d and (k[1] != PLAIN) == marked
                    ]
                    if not group:
                        continue
                    found = [r for r in group if r["found"]]
                    ratio = [r["centre_err_px"] / r["centre_sigma_px"] for r in found]
                    errs = [r["centre_err_px"] for r in found]
                    unref = sum(1 for r in found if not r["refined"])
                    above2 = sum(1 for v in ratio if v > 2.0)
                    print_(
                        f"  {scene} {d:g} m {'marked' if marked else 'plain'}: found "
                        f"{len(found)}/{len(group)}, not refined {unref}, largest error "
                        f"{max(errs, default=math.nan):.3f} px, largest error/sigma "
                        f"{max(ratio, default=math.nan):.2f}, error > 2 sigma {above2} "
                        f"({100.0 * above2 / max(1, len(found)):.1f} %)"
                    )
    compare_circles(old_rows, new_rows, print_)


def _floats(text: str) -> list[float]:
    return [float(v) for v in text.split(",") if v.strip()]


def main(argv: list[str] | None = None) -> int:
    import argparse
    import time

    ap = argparse.ArgumentParser(
        prog="python -m flopshot.synth.study.marking.stress",
        description="The saturated stress set of the detector with a marked ball (issue #302).",
    )
    sub = ap.add_subparsers(dest="command", required=True)
    r = sub.add_parser("run", help="run the detector on the set")
    r.add_argument("--out", type=Path, required=True, help="the JSON lines file")
    r.add_argument("--detector-file", default=None, help="another classic.py")
    r.add_argument("--images", type=Path, default=None, help="a folder for the frames")
    r.add_argument("--seeds", default=",".join(str(s) for s in SEEDS))
    r.add_argument("--orientations", type=int, default=ORIENTATIONS)
    r.add_argument("--mark-albedo", default=",".join(f"{a:g}" for a in MARK_ALBEDOS))
    r.add_argument("--distances", default=",".join(f"{d:g}" for d in DISTANCES_M))
    r.add_argument("--strobe", type=float, default=STROBE_FACTOR)
    r.add_argument("--no-plain", action="store_true", help="no plain ball")
    c = sub.add_parser("compare", help="compare two runs")
    c.add_argument("first", type=Path)
    c.add_argument("second", type=Path)
    args = ap.parse_args(argv)
    if args.command == "compare":
        compare(args.first, args.second)
        return 0
    t0 = time.perf_counter()
    n = run(
        args.out,
        detector_file=args.detector_file,
        seeds=[int(s) for s in args.seeds.split(",") if s.strip()],
        orientations=args.orientations,
        albedos=_floats(args.mark_albedo),
        distances=_floats(args.distances),
        strobe=args.strobe,
        plain=not args.no_plain,
        images=args.images,
        log=lambda text: print(f"{text}: {time.perf_counter() - t0:.0f} s", file=sys.stderr),
    )
    print(f"{n} rows in {time.perf_counter() - t0:.0f} s", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
