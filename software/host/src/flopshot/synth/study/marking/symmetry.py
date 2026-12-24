"""The near-symmetries of a dot pattern (issue #305; ball-marking-pattern.md section 6.1): the
turns of the ball frame for which the turned pattern agrees with a ball image nearly as well as
the true orientation, or better.

This module has the images, the search of the near-symmetries and the first part of the study
(``turns``) and the comparison of candidate patterns (``candidates``). The parts with full shots
(``mix``, ``tracker``, ``check``) are in ``symmetry_shots``; the command is
``symmetry_cli``.

The study uses the orientation step of the analysis (``flopshot.analysis.orientation``: the
pixels, the levels, the scores, the refinement and the two searches) as it is. It has no copy of
that code, thus a change of the levels changes the results of the study.

Words
-----

- **View**: one orientation of the ball at one place in the view of the cameras. The
  orientations are the super-Fibonacci grid of SO(3) (``orientation.so3_grid``): the directions
  from the ball to the camera cover the sphere, and the turns about them too. View ``i`` takes
  the club, the speed, the spin and the flash from ``measure.make_shot(seed, i)``: thus the lit
  part of the ball image is the lit part of a real place of a shot (cameras A and B, 0.5 m and
  0.7 m, the strobe of the enclosure).
- **Kind** of an image: ``ideal`` (the nominal dots, the true circle) or ``real`` (each dot
  moved by 1.5 degrees, a circle error of 0.25 px: section 5.2 of the document). The two have
  the motion blur, the lens blur and the noise of the renderer.
- **Turn** ``T``: a wrong orientation is ``R_unit_ball T`` (``T = R_true^T R_wrong``, a
  rotation in the ball frame). When an image of the orientation ``R`` agrees with ``R T``, an
  image of ``R T`` agrees with ``R``: ``T`` and its inverse are the same near-symmetry.
- **True score**: the fine score of the orientation that ``search_local`` finds from the true
  orientation (within ``TRUE_DEG`` of it). **Margin**: the true score less the score of a wrong
  orientation. A margin of 0 or less is a **real ambiguity**: the image itself prefers the
  wrong orientation, and no better search of this image can correct it.
- The **thorough search** (``wrong_orientations``) keeps many more starts than the search of
  the analysis: the ``THOROUGH_KEEP`` best starts of the coarse level, in place of 12, and
  ``THOROUGH_FINE`` at the fine level, in place of 2 or 3.
- **Result of the search** of the analysis on one image alone (``search_global``): ``right``
  (within ``TRUE_DEG`` of the truth), ``ambiguity`` (wrong, with a score that is not less than
  the true score) or ``search`` (wrong, but the true orientation has the higher score: the
  search lost it).
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable, Iterable, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

import numpy as np

from flopshot.analysis import orientation as ori
from flopshot.analysis.pattern import MarkPattern
from flopshot.synth.constants import IMAGE_HEIGHT_PX, IMAGE_WIDTH_PX
from flopshot.synth.objects.marked import (
    BallPattern,
    DotSet,
    candidate_dotset,
    load_dotset,
    tangent_turn,
)
from flopshot.synth.study.marking import measure as ms
from flopshot.synth.study.marking import render as rd

SEED = 305
KINDS = ("ideal", "real")
PLACEMENT_DEG = 1.5
CIRCLE_SIGMA_PX = 0.25
#: An orientation within this angle of the truth is right; a turn of more is a wrong one.
TRUE_DEG = 12.0
#: The thorough search: the starts of the coarse level, of the middle levels and of the fine
#: level, and the smallest score of the middle levels less the best one.
THOROUGH_KEEP = 60
THOROUGH_MIDDLE = 30
THOROUGH_FINE = 8
#: The wrong orientations with a smaller margin are in the table of the turns.
MARGIN_MAX = 0.20
#: Two turns are the same near-symmetry when they are nearer than this (degrees).
CLUSTER_DEG = 10.0
CAMERAS = ("a", "b")


# ---------------------------------------------------------------- the patterns


def dotset(name: str) -> DotSet:
    """A dot pattern by its name (``candidate_dotset``), by a list of the dots of ``a1`` that
    are NOT painted (``a1-minus:3,9,18``: the numbers of the jig, from 1) or from a pattern
    file (``*.json``)."""
    if name.startswith("a1-minus:"):
        out = {int(v) for v in name.split(":", 1)[1].split(",") if v.strip()}
        a1 = candidate_dotset("a1")
        n = len(a1.radii_m)
        if not out <= set(range(1, n + 1)):
            raise ValueError(f"the dots of a1 have the numbers 1 to {n}")
        return a1.subset([i for i in range(n) if i + 1 not in out], name)
    if name.endswith(".json"):
        return load_dotset(name, Path(name).stem)
    return candidate_dotset(name)


def mark_pattern(ds: DotSet) -> MarkPattern:
    """The dot set as the pattern of the analysis."""
    return MarkPattern(ds.name, ds.directions_ball, ds.radii_m)


def dotset_json(ds: DotSet) -> str:
    """The dot set in the format of the pattern files (each radius is a size of its own)."""
    sizes = sorted({round(2000.0 * r, 3) for r in ds.radii_m})
    names = {s: f"d{s:g}" for s in sizes}
    dots = [
        {"id": i + 1, "size": names[round(2000.0 * r, 3)], "unit": [round(float(c), 6) for c in d]}
        for i, (d, r) in enumerate(zip(ds.directions_ball, ds.radii_m, strict=True))
    ]
    head = {
        "name": ds.name,
        "status": "a candidate of the study of issue #305, not a pattern of the jig",
        "dot_diameter_mm": {names[s]: s for s in sizes},
        "dots": dots,
    }
    return json.dumps(head, indent=1) + "\n"


# ---------------------------------------------------------------- the images


@dataclass(frozen=True, slots=True, eq=False)
class View:
    """One ball image of the study: the full frame, the circle that the measurement gets, and
    the truth."""

    camera: str
    flash: int
    t_us: float
    image: np.ndarray
    circle: tuple[float, float, float]
    R_unit_ball: np.ndarray


def full_frame(b: rd.BallImage) -> np.ndarray:
    """The crop of the renderer in a dark full frame (the analysis uses full frames)."""
    out = np.zeros((IMAGE_HEIGHT_PX, IMAGE_WIDTH_PX), dtype=np.uint8)
    h, w = b.image.shape
    out[b.y0 : b.y0 + h, b.x0 : b.x0 + w] = b.image
    return out


@cache
def setup(distance_m: float) -> rd.Setup:
    """The unit at one distance. 4 samples for each pixel side and for the blur: the crop has
    256 rays for each pixel (``render.setup`` has 4096)."""
    return rd.setup(distance_m, supersample=4, blur_samples=4)


def rendered_pattern(ds: DotSet, kind: str, seed: int) -> BallPattern:
    """The dots of the rendered ball: nominal, or moved by ``PLACEMENT_DEG`` (``real``)."""
    if kind == "real":
        rng = np.random.default_rng([seed, 1305])
        d = tangent_turn(ds.directions(), math.radians(PLACEMENT_DEG), rng)
        ds = DotSet(ds.name + "-moved", tuple(map(tuple, d)), ds.radii_m)
    return BallPattern("dotset", mark_albedo=0.08, dotset=ds)


def circle_of(b: rd.BallImage, kind: str, rng: np.random.Generator) -> tuple[float, float, float]:
    e = rng.normal(0.0, CIRCLE_SIGMA_PX, size=3) if kind == "real" else np.zeros(3)
    return (b.circle.x_px + e[0], b.circle.y_px + e[1], b.circle.r_px + e[2])


def pixels(view: View, distance_m: float) -> ori.Pixels:
    rig = setup(distance_m).rig
    cam: Any = view.camera
    return ori.image_pixels(view.image, view.circle, rig.model(cam), rig.pose(cam)[0])


def views(
    ds: DotSet, kind: str, distance_m: float, index: int, count: int, seed: int
) -> list[View]:
    """The images of view ``index`` of ``count`` in the two cameras (a camera without the full
    ball image gives none)."""
    su = setup(distance_m)
    shot = ms.make_shot(seed, index)
    rng = np.random.default_rng([seed, index, int(round(1000 * distance_m)), KINDS.index(kind)])
    flashes = rd.flash_pattern(shot.first_after_us, rd.PROFILE.after, rd.DT_DEFAULT_US).flashes()
    r_view = ori.so3_grid(count)[index]
    pat = rendered_pattern(ds, kind, shot.noise_seed)
    still = rd.make_marked_ball(shot.spec, su.geometry, rd.with_r0(pat, np.eye(3)))
    # The flash: a random one of those with a ball image in the two cameras (else the first).
    order = [int(k) for k in rng.permutation(len(flashes))]
    best: list[View] = []
    for k in order:
        f = flashes[k]
        r0 = still.orientation(float(f.t_us)).T @ r_view
        ball = rd.make_marked_ball(shot.spec, su.geometry, rd.with_r0(pat, r0))
        out = []
        for cam in CAMERAS:
            b = rd.render_flash(su, ball, cam, f, noise_seed=shot.noise_seed + 7919 * k)  # type: ignore[arg-type]
            if b is not None:
                c = circle_of(b, kind, rng)
                out.append(View(cam, k, b.t_us, full_frame(b), c, b.R_unit_ball))
        if len(out) > len(best):
            best = out
        if len(best) == 2:
            break
    return best


# ---------------------------------------------------------------- the search of the wrong turns


def turn_angle_axis(t: np.ndarray) -> tuple[float, float, float]:
    """The angle of a turn (degrees) and its axis as the latitude and the longitude of the ball
    frame of the jig (degrees)."""
    v = ori.matrix_to_rotvec(t)
    a = float(np.linalg.norm(v))
    n = v / a if a > 1e-12 else np.array([0.0, 0.0, 1.0])
    lat = math.degrees(math.asin(float(np.clip(n[2], -1.0, 1.0))))
    return math.degrees(a), lat, math.degrees(math.atan2(n[1], n[0]))


def separated(rs: np.ndarray, sc: np.ndarray, count: int, sep_deg: float) -> np.ndarray:
    """The indices of the best orientations that are more than ``sep_deg`` apart."""
    chosen: list[int] = []
    left = np.argsort(-sc)
    while left.size and len(chosen) < count:
        i = int(left[0])
        chosen.append(i)
        left = left[ori.angles_deg(rs[left], rs[i]) > sep_deg]
    return np.asarray(chosen, dtype=int)


def true_result(lv: ori.Levels, r_true: np.ndarray) -> ori.SearchResult | None:
    """The refinement from the true orientation, or ``None`` when it leaves the truth."""
    res = ori.search_local(lv, r_true)
    return res if ori.angle_deg(res.R_unit_ball, r_true) <= TRUE_DEG else None


def fine_results(lv: ori.Levels, starts: np.ndarray, from_sigma: float = 2.0) -> list[Any]:
    """``search_local`` from each start: (orientation, fine score)."""
    out = [ori.search_local(lv, r, from_sigma=from_sigma) for r in starts]
    return [(o.R_unit_ball, o.score) for o in out]


def wrong_orientations(
    lv: ori.Levels,
    r_true: np.ndarray,
    *,
    keep: int = THOROUGH_KEEP,
    middle: int = THOROUGH_MIDDLE,
    fine: int = THOROUGH_FINE,
) -> list[tuple[np.ndarray, float]]:
    """The wrong orientations of one image with the highest fine scores (the thorough search of
    the module text), the best one first. All are more than ``TRUE_DEG`` from the truth and
    from each other."""
    coarse = lv.get(ori.SIGMA_COARSE_DEG)
    grid = ori.so3_grid(ori.GRID_SIZE)
    grid = grid[ori.angles_deg(grid, r_true) > TRUE_DEG]
    sc = ori.scores(coarse, grid)
    cur = grid[separated(grid, sc, keep, 12.0)]
    step = 0.6 * ori.SIGMA_COARSE_DEG
    cur, sc = ori.refine(coarse, cur, step, ori.SIGMA_COARSE_DEG / 4.0, max_iter=10)
    step = ori.SIGMA_COARSE_DEG / 2.0
    count = middle
    for sig in ori.SIGMA_LEVELS_DEG:
        far = ori.angles_deg(cur, r_true) > TRUE_DEG
        cur, sc = cur[far], sc[far]
        cur = cur[separated(cur, sc, count, 6.0)]
        cur, sc = ori.refine(lv.get(sig), cur, step, sig / 4.0, max_iter=10)
        step = sig / 2.0
        count = 2 * fine
    far = ori.angles_deg(cur, r_true) > TRUE_DEG
    cur, sc = cur[far], sc[far]
    cur = cur[separated(cur, sc, fine, TRUE_DEG)]
    out = [
        (r, s)
        for r, s in fine_results(lv, cur, ori.SIGMA_LEVELS_DEG[-1])
        if ori.angle_deg(r, r_true) > TRUE_DEG
    ]
    return sorted(out, key=lambda x: -x[1])


def coarse_score(lv: ori.Levels, r: np.ndarray) -> float:
    """The best coarse score near ``r`` (the value that the search sees at that place)."""
    _, sc = ori.refine(lv.get(ori.SIGMA_COARSE_DEG), r[None], 4.8, 2.0, max_iter=10)
    return float(sc[0])


def search_class(found: ori.SearchResult, r_true: np.ndarray, true_score: float) -> str:
    """``right``, ``ambiguity`` or ``search`` (module text)."""
    if ori.angle_deg(found.R_unit_ball, r_true) <= TRUE_DEG:
        return "right"
    return "ambiguity" if found.score >= true_score - 1e-4 else "search"


# ---------------------------------------------------------------- part A: the turns


@dataclass(frozen=True, slots=True)
class ViewTask:
    pattern: str
    kind: str
    distance_m: float
    index: int
    count: int
    seed: int


VIEW_COLUMNS = (
    "pattern",
    "kind",
    "distance_m",
    "view",
    "camera",
    "marks",
    "marks_wrong",
    "lit_px",
    "coarse_px",
    "true_score",
    "true_err_deg",
    "true_coarse",
    "wrong_score",
    "wrong_deg",
    "wrong_coarse",
    "margin",
    "wrong_pair_margin",
    "search",
    "search_deg",
    "search_score",
)
TURN_COLUMNS = (
    "pattern",
    "kind",
    "distance_m",
    "view",
    "camera",
    "angle_deg",
    "axis_lat_deg",
    "axis_lon_deg",
    "true_score",
    "score",
    "margin",
    "pair_margin",
    "coarse_margin",
    "marks",
    "facing_lat_deg",
    "facing_lon_deg",
)


def _r(x: float, n: int = 4) -> float:
    x = float(x)
    return round(x, n) if math.isfinite(x) else float("nan")


def run_view(task: ViewTask) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The rows of one view: one for each image, and one for each wrong orientation with a
    margin of less than ``MARGIN_MAX``."""
    ds = dotset(task.pattern)
    pat = mark_pattern(ds)
    head = {
        "pattern": task.pattern,
        "kind": task.kind,
        "distance_m": task.distance_m,
        "view": task.index,
    }
    items = []
    for v in views(ds, task.kind, task.distance_m, task.index, task.count, task.seed):
        px = pixels(v, task.distance_m)
        lv = ori.Levels(px, pat)
        items.append((v, px, lv, true_result(lv, v.R_unit_ball)))
    rows: list[dict[str, Any]] = []
    turns: list[dict[str, Any]] = []
    for k, (v, px, lv, true) in enumerate(items):
        r_true = v.R_unit_ball
        n_true = 0.0 if true is None else true.score
        found = ori.search_global(lv)
        wrong = wrong_orientations(lv, r_true)
        other = items[1 - k] if len(items) == 2 else None

        def pair_margin(r: np.ndarray, sc: float, true_sc: float, o: Any = other) -> float:
            """The margin of the sum of the scores of the two cameras, divided by 2."""
            if o is None or o[3] is None:
                return float("nan")
            loc = ori.search_local(o[2], r)
            if ori.angle_deg(loc.R_unit_ball, r) > 6.0:  # it left the wrong orientation
                loc_sc = float(ori.scores(o[2].get(ori.SIGMA_FINE_DEG), r[None])[0])
            else:
                loc_sc = loc.score
            return 0.5 * ((true_sc - sc) + (o[3].score - loc_sc))

        w_r, w_s = wrong[0] if wrong else (np.eye(3), float("nan"))
        coarse_true = coarse_score(lv, r_true)
        cls = search_class(found, r_true, n_true)
        marks = ori.marks_in_view(px, pat, r_true, 15)
        rows.append(
            {
                **head,
                "camera": v.camera,
                "marks": marks,
                "marks_wrong": ori.marks_in_view(px, pat, w_r, 15) if wrong else 0,
                "lit_px": px.n_unit.shape[0] * px.stride**2,
                "coarse_px": lv.get(ori.SIGMA_COARSE_DEG).w.size,
                "true_score": _r(n_true, 5),
                "true_err_deg": _r(
                    float("nan") if true is None else ori.angle_deg(true.R_unit_ball, r_true), 3
                ),
                "true_coarse": _r(coarse_true, 5),
                "wrong_score": _r(w_s, 5),
                "wrong_deg": _r(turn_angle_axis(r_true.T @ w_r)[0], 2),
                "wrong_coarse": _r(coarse_score(lv, w_r), 5) if wrong else float("nan"),
                "margin": _r(n_true - w_s, 5),
                "wrong_pair_margin": _r(pair_margin(w_r, w_s, n_true), 5) if wrong else "",
                "search": cls,
                "search_deg": _r(ori.angle_deg(found.R_unit_ball, r_true), 3),
                "search_score": _r(found.score, 5),
            }
        )
        cam: Any = v.camera
        su = setup(task.distance_m)
        r_uc, _ = su.rig.pose(cam)
        # The direction from the ball to the camera, in the ball frame.
        ray = su.rig.model(cam).rays_cam(np.array([v.circle[0]]), np.array([v.circle[1]]))[0]
        face = -(r_true.T @ (r_uc @ ray))
        for r, s in wrong:
            if n_true - s >= MARGIN_MAX:
                continue
            ang, lat, lon = turn_angle_axis(r_true.T @ r)
            turns.append(
                {
                    **head,
                    "camera": v.camera,
                    "angle_deg": _r(ang, 2),
                    "axis_lat_deg": _r(lat, 2),
                    "axis_lon_deg": _r(lon, 2),
                    "true_score": _r(n_true, 5),
                    "score": _r(s, 5),
                    "margin": _r(n_true - s, 5),
                    "pair_margin": _r(pair_margin(r, s, n_true), 5),
                    "coarse_margin": _r(coarse_true - coarse_score(lv, r), 5),
                    "marks": marks,
                    "facing_lat_deg": _r(math.degrees(math.asin(np.clip(face[2], -1, 1))), 1),
                    "facing_lon_deg": _r(math.degrees(math.atan2(face[1], face[0])), 1),
                }
            )
    return rows, turns


def parallel(fn: Callable[[Any], Any], tasks: Sequence[Any], workers: int) -> list[Any]:
    """The results of the tasks in the sequence of the tasks (``workers`` processes)."""
    if workers <= 1:
        return [fn(t) for t in tasks]
    with ProcessPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(fn, tasks, chunksize=4))


def run_turns(
    patterns: Iterable[str],
    *,
    count: int,
    kinds: Sequence[str] = KINDS,
    distances: Sequence[float] = ms.DISTANCES_M,
    seed: int = SEED,
    workers: int = 1,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Part A for each pattern: the rows of ``run_view`` of all views."""
    tasks = [
        ViewTask(p, k, d, i, count, seed)
        for p in patterns
        for k in kinds
        for d in distances
        for i in range(count)
    ]
    rows: list[dict[str, Any]] = []
    turns: list[dict[str, Any]] = []
    for a, b in parallel(run_view, tasks, workers):
        rows += a
        turns += b
    return rows, turns


# ---------------------------------------------------------------- the clusters of the turns


def turn_matrix(angle_deg: float, lat_deg: float, lon_deg: float) -> np.ndarray:
    la, lo = math.radians(lat_deg), math.radians(lon_deg)
    n = np.array([math.cos(la) * math.cos(lo), math.cos(la) * math.sin(lo), math.sin(la)])
    return ori.rotvec_to_matrix(math.radians(angle_deg) * n)


@dataclass(frozen=True, slots=True, eq=False)
class Cluster:
    """One near-symmetry: the member turns nearest to its centre turn ``T``."""

    T: np.ndarray
    members: tuple[int, ...]


def clusters(turns: Sequence[dict[str, Any]]) -> list[Cluster]:
    """The near-symmetries of a list of turns: the turn with the most other turns (or their
    inverse) within ``CLUSTER_DEG`` is the centre of the first cluster; its members leave the
    list, and so on. The centre becomes the mean of its members. The most frequent first."""
    if not turns:
        return []
    ts = np.stack(
        [turn_matrix(t["angle_deg"], t["axis_lat_deg"], t["axis_lon_deg"]) for t in turns]
    )
    inv = np.swapaxes(ts, 1, 2)
    n = len(turns)
    near = np.zeros((n, n), dtype=bool)
    direct = np.zeros((n, n), dtype=bool)
    for i in range(n):
        a, b = ori.angles_deg(ts, ts[i]), ori.angles_deg(inv, ts[i])
        near[i] = np.minimum(a, b) <= CLUSTER_DEG
        direct[i] = a <= b
    left = np.ones(n, dtype=bool)
    out = []
    while np.any(left):
        votes = np.where(left, np.sum(near & left[None, :], axis=1), -1)
        i = int(np.argmax(votes))
        idx = np.nonzero(near[i] & left)[0]
        m = np.mean([ts[j] if direct[i, j] else inv[j] for j in idx], axis=0)
        u, _, vt = np.linalg.svd(m)
        out.append(Cluster(u @ vt, tuple(int(j) for j in idx)))
        left[idx] = False
    return out


CLUSTER_COLUMNS = (
    "pattern",
    "turn",
    "angle_deg",
    "axis_lat_deg",
    "axis_lon_deg",
    "images",
    "views",
    "ideal",
    "real",
    "images_wrong_wins",
    "score_max",
    "margin_median",
    "margin_min",
    "pair_margin_median",
    "pair_margin_min",
    "marks_median",
    "matched_dots",
)


def matched_dots(ds: DotSet, t: np.ndarray, within_deg: float = 6.0) -> str:
    """The dots of the pattern that a turn puts on another dot of the same size (numbers of the
    jig, ``from>to``): the direction of dot ``i`` turned by ``T^T`` is a direction ``j``."""
    d, r = ds.directions(), ds.radii()
    c = np.clip((d @ t) @ d.T, -1.0, 1.0)
    ang = np.degrees(np.arccos(c))
    out = []
    for i in range(d.shape[0]):
        j = int(np.argmin(ang[i]))
        if ang[i, j] <= within_deg and abs(r[i] - r[j]) < 1e-9 and i != j:
            out.append(f"{i + 1}>{j + 1}")
    return " ".join(out)


def cluster_rows(pattern: str, turns: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """The table of the near-symmetries of one pattern (all its turns of ``run_turns``)."""
    rows = []
    ds = dotset(pattern)
    sel = [t for t in turns if t["pattern"] == pattern]
    for k, c in enumerate(clusters(sel)):
        m = [sel[i] for i in c.members]
        ang, lat, lon = turn_angle_axis(c.T)
        mg = np.array([t["margin"] for t in m])
        pm = np.array([t["pair_margin"] for t in m], dtype=np.float64)
        pm = pm[np.isfinite(pm)]
        rows.append(
            {
                "pattern": pattern,
                "turn": k + 1,
                "angle_deg": _r(ang, 1),
                "axis_lat_deg": _r(lat, 1),
                "axis_lon_deg": _r(lon, 1),
                "images": len(m),
                "views": len({(t["distance_m"], t["view"], t["kind"]) for t in m}),
                "ideal": sum(t["kind"] == "ideal" for t in m),
                "real": sum(t["kind"] == "real" for t in m),
                "images_wrong_wins": int(np.sum(mg <= 0.0)),
                "score_max": _r(max(t["score"] for t in m), 4),
                "margin_median": _r(float(np.median(mg)), 4),
                "margin_min": _r(float(mg.min()), 4),
                "pair_margin_median": _r(float(np.median(pm)), 4) if pm.size else float("nan"),
                "pair_margin_min": _r(float(pm.min()), 4) if pm.size else float("nan"),
                "marks_median": _r(float(np.median([t["marks"] for t in m])), 1),
                "matched_dots": matched_dots(ds, c.T),
            }
        )
    return rows


SUMMARY_COLUMNS = (
    "pattern",
    "kind",
    "distance_m",
    "images",
    "marks_median",
    "marks_min",
    "margin_median",
    "margin_p1",
    "margin_min",
    "share_wrong_wins",
    "share_below_0.02",
    "share_below_0.05",
    "share_below_0.10",
    "share_pair_wrong_wins",
    "share_pair_below_0.05",
    "search_wrong_ambiguity",
    "search_wrong_search",
    "true_err_median_deg",
    "true_err_p95_deg",
)


def summary_rows(rows: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """One row for each pattern, kind and distance."""
    out = []
    keys = list(dict.fromkeys((r["pattern"], r["kind"], r["distance_m"]) for r in rows))
    for key in keys:
        s = [r for r in rows if (r["pattern"], r["kind"], r["distance_m"]) == key]
        mg = np.array([r["margin"] for r in s], dtype=np.float64)
        mg = np.where(np.isfinite(mg), mg, 1.0)
        pm = np.array([r["wrong_pair_margin"] or np.nan for r in s], dtype=np.float64)
        marks = np.array([r["marks"] for r in s])
        err = np.array([r["true_err_deg"] for r in s], dtype=np.float64)
        out.append(
            {
                "pattern": key[0],
                "kind": key[1],
                "distance_m": key[2],
                "images": len(s),
                "marks_median": _r(float(np.median(marks)), 1),
                "marks_min": int(marks.min()),
                "margin_median": _r(float(np.median(mg)), 3),
                "margin_p1": _r(float(np.percentile(mg, 1)), 4),
                "margin_min": _r(float(mg.min()), 4),
                "share_wrong_wins": _r(float(np.mean(mg <= 0.0)), 5),
                "share_below_0.02": _r(float(np.mean(mg < 0.02)), 5),
                "share_below_0.05": _r(float(np.mean(mg < 0.05)), 5),
                "share_below_0.10": _r(float(np.mean(mg < 0.10)), 5),
                "share_pair_wrong_wins": _r(float(np.mean(pm <= 0.0)), 5),
                "share_pair_below_0.05": _r(float(np.mean(pm < 0.05)), 5),
                "search_wrong_ambiguity": sum(r["search"] == "ambiguity" for r in s),
                "search_wrong_search": sum(r["search"] == "search" for r in s),
                "true_err_median_deg": _r(float(np.nanmedian(err)), 3),
                "true_err_p95_deg": _r(float(np.nanpercentile(err, 95)), 3),
            }
        )
    return out


__all__ = [
    "Cluster",
    "View",
    "ViewTask",
    "cluster_rows",
    "clusters",
    "dotset",
    "dotset_json",
    "mark_pattern",
    "matched_dots",
    "run_turns",
    "run_view",
    "summary_rows",
    "turn_angle_axis",
    "turn_matrix",
    "views",
    "wrong_orientations",
]
