"""The ball finder of the tee watcher with marked balls: measurements (issues #300 and #301).

``python -m flopshot.synth.study.marking.tee_finder <command>``. Synthetic and drawn images
only. Each command prints a table; nothing is written to the disk.

- ``rings``: the scenes ``tee`` of the marking study (``fragment``: the ball at rest on the tee,
  cameras A and B, 0.5 m and 0.7 m), pattern ``a1`` with the mark albedo ``--albedo``, 8 random
  orientations for each seed of ``--seeds`` (for example ``--seeds 1,2,3`` for other seeds).
  For each distance and camera: the found count of the marked ball and of the plain ball (the
  view of the last lit frame is ``still`` at the true centre, as
  ``tests/test_teewatch_marked_render.py``; "not found" thus also means "not still yet at the
  last lit frame"); the largest centre and radius difference of the marked ball from the
  plain ball when both are found, and each scene out of the limits of the tests
  (``CENTRE_LIMIT_PX``, ``RADIUS_LIMIT``); the two parts of the ring test of the finder (step
  3 of ``flopshot.teewatch.finder``: the dark part of the inner and of the outer ring of the
  first disc of the ball region) over all lit frames of the plain ball and over all lit
  frames of the marked ball. Then one line for each marked scene that is not found, with its
  state at the last lit frame and the ring parts of its lit frames. Issue #300.
- ``time``: the time of ``TeeWatcher.feed`` for the worst frame of review 2 of pull request
  #297 (10 bright squares of ball size with 30 dark dots each, ``_rough_squares``) in stream
  mode, with and without a reference radius, and for the drawn tee scene. Issue #300.
- ``dots``: a dark dot of the size of the 5.5 mm dots of ``a1`` on the outline of a ball on a
  tee (drawn), and the rendered scenes with many random orientations: how many scenes lose the
  ball because the dot is on the lower outline above the tee. Issue #301.
"""

from __future__ import annotations

import argparse
import math
import time
from collections.abc import Sequence

import cv2
import numpy as np

from flopshot.synth.camera import CAMERAS
from flopshot.synth.constants import BALL_RADIUS_M
from flopshot.synth.render import expose
from flopshot.synth.study.marking import fragment as F
from flopshot.teewatch import TeeWatchConfig, TeeWatcher, TeeZone
from flopshot.teewatch import finder as Fi
from flopshot.teewatch import watcher as W

DEFAULT_SEEDS = (7, 11, 13, 102, 2026)
#: The limits of ``tests/test_teewatch_marked_render.py``: the centre of the marked ball from the
#: centre of the plain ball (px), and the radius difference (a fraction of the plain radius).
CENTRE_LIMIT_PX = 1.5
RADIUS_LIMIT = 0.025

# --------------------------------------------------------------------------- the ring test


def first_disc_rings(image: np.ndarray, r_min: float, r_max: float) -> tuple[Fi.Ring, float] | None:
    """The ring of the first disc of the largest bright region of ``image`` (steps 0 to 3 of
    ``flopshot.teewatch.finder``; no step 7) and the radius of the ring test. None: no region
    of ball size."""
    background = Fi.median_int(image[:: Fi.TEE_BACKGROUND_STEP, :: Fi.TEE_BACKGROUND_STEP])
    threshold = Fi.bright_threshold(background, Fi.TEE_ABOVE_BACKGROUND, Fi.TEE_MIN_LEVEL)
    smooth = cv2.blur(image, (Fi.TEE_BLUR_PX, Fi.TEE_BLUR_PX))
    _, mask = cv2.threshold(smooth, threshold - 1, 1, cv2.THRESH_BINARY)
    n, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    if n <= 1:
        return None
    i = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    if stats[i, cv2.CC_STAT_AREA] < 0.8 * math.pi * r_min * r_min:
        return None
    x, y, w, h = (int(v) for v in stats[i, :4])
    comp = np.zeros((h + 2, w + 2), np.uint8)
    comp[1:-1, 1:-1] = labels[y : y + h, x : x + w] == i
    holes = Fi.fill_holes(comp, r_max)
    dist = cv2.distanceTransform(holes, cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
    filled = holes
    if Fi._dents_can_give_a_ball(holes, dist, r_min, r_max):
        filled = Fi.fill_dents(holes, float(dist.max()), [Fi.TEE_DENT_REGION_CALLS])
    dist = cv2.distanceTransform(filled, cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
    _, dmax, _, (px, py) = cv2.minMaxLoc(dist)
    cx, cy, r = Fi._disc_fit(filled, dmax, px, py)
    if r == 0.0:
        return None
    base = min(r, dmax - 0.5)
    return Fi.ring_dark_parts(holes, cx, cy, base), base


def lit_frames(
    unit: F.Unit, electrons: np.ndarray, cam: str, key: Sequence[int]
) -> tuple[list, list[np.ndarray], tuple[float, float, float], tuple[float, float]]:
    """The watcher views and the searched images (the images that the watcher gives to
    ``find_spots``: its search region of the lit frame less the unlit frame before it) of the
    lit frames of one scene, as ``tests/test_teewatch_marked_render.watch_views``; the true
    centre and radius in the crop; the radius range of the watcher."""
    tee = unit.tee[cam]  # type: ignore[index]
    x0, y0, _, _ = tee.crop
    p = tee.projection
    r = p.outline_r_px
    zone = TeeZone(p.outline_x_px - x0, p.outline_y_px - y0, F.TEE_ZONE_FRACTION * r)
    watcher = TeeWatcher(TeeWatchConfig(zones={cam: zone}, ball_r_ref_px={cam: r}))  # type: ignore[dict-item]
    lit_e = F.crop(electrons, tee.crop)
    dark_e = np.zeros_like(lit_e)
    sensor = unit.rig.sensor(cam)  # type: ignore[arg-type]
    period_s = (1_000_000 // F.WATCH_HZ) * 1e-6
    views, searches = [], []
    seen: list[np.ndarray] = []
    original = W.find_spots

    def spy(search: np.ndarray, r_min: float, r_max: float) -> Fi.FindResult:
        seen.append(search)  # the image that the watcher searches
        return original(search, r_min, r_max)

    W.find_spots = spy
    try:
        for i in range(F.TEE_FRAMES):
            lit = i % F.WATCH_FLASH_DIV == 0
            rng = np.random.default_rng([*key, 1, CAMERAS.index(cam), i])  # type: ignore[arg-type]
            image = expose(lit_e if lit else dark_e, sensor, rng)
            seen.clear()
            v = watcher.feed(cam, i * period_s, image, lit)  # type: ignore[arg-type]
            if lit:
                views.append(v)
                searches.append(seen[-1] if seen else np.zeros((1, 1), np.uint8))
    finally:
        W.find_spots = original
    truth = (p.outline_x_px - x0, p.outline_y_px - y0, r)
    return views, searches, truth, watcher.radius_range(cam)  # type: ignore[arg-type]


def is_found(view, truth: tuple[float, float, float]) -> bool:
    tx, ty, r = truth
    return (
        view.state == "still"
        and view.ball is not None
        and math.dist((view.ball.x, view.ball.y), (tx, ty)) <= F.MATCH_FRACTION * r
    )


def difference(marked_view, plain_view) -> tuple[float, float]:
    """The centre distance (px) and the radius difference (a fraction of the plain radius) of
    the ball of ``marked_view`` from the ball of ``plain_view`` (both views have a ball)."""
    m, p = marked_view.ball, plain_view.ball
    return math.dist((m.x, m.y), (p.x, p.y)), (m.r - p.r) / p.r


def out_of_limits(dc: float, dr: float) -> bool:
    return dc > CENTRE_LIMIT_PX or abs(dr) > RADIUS_LIMIT


def scene_rings(searches: list[np.ndarray], r_range: tuple[float, float]) -> list[tuple]:
    out = []
    for s in searches:
        rings = first_disc_rings(s, *r_range)
        if rings is not None:
            out.append(rings)
    return out


def _ring_text(rings: list[tuple[Fi.Ring, float]]) -> str:
    if not rings:
        return "no region"
    inner = [g.inner for g, _ in rings]
    outer = [g.outer for g, _ in rings]
    both = [(g.inner + g.outer) / 2.0 for g, _ in rings]
    arcs = [g.arcs() for g, _ in rings]
    passed = sum(Fi.ring_passes(g, r) for g, r in rings)
    return (
        f"inner {min(inner):.3f}..{max(inner):.3f}, outer {min(outer):.3f}..{max(outer):.3f}, "
        f"both {min(both):.3f}..{max(both):.3f}, arcs of the inner ring {min(arcs)}..{max(arcs)}; "
        f"{passed}/{len(rings)} frames pass"
    )


def run_rings(seeds: Sequence[int], albedo: float, count: int) -> None:
    base = F.make_pattern("a1", albedo)
    for distance in F.DISTANCES_M:
        unit = F.make_unit(distance)
        di = F.DISTANCES_M.index(distance)
        found = {c: 0 for c in CAMERAS}
        found_plain = {c: 0 for c in CAMERAS}
        total = 0
        misses = []
        largest = {c: [0.0, 0.0] for c in CAMERAS}  # centre (px), radius (fraction, signed)
        outside: list[tuple] = []
        plain_rings: dict[str, list] = {c: [] for c in CAMERAS}
        marked_rings: dict[str, list] = {c: [] for c in CAMERAS}
        for seed in seeds:
            for oi, (name, rot) in enumerate(F.orientation_set(base, seed, count, False)):
                electrons = F.marked_tee(unit, F.with_orientation(base, rot))
                total += 1
                for cam in CAMERAS:
                    key = (seed, di, oi)
                    pv, ps, truth, rr = lit_frames(unit, unit.tee_plain[cam], cam, key)  # type: ignore[index]
                    plain_found = is_found(pv[-1], truth)
                    found_plain[cam] += plain_found
                    plain_rings[cam].extend(scene_rings(ps, rr))
                    mv, ms, truth, rr = lit_frames(unit, electrons[cam], cam, key)
                    rings = scene_rings(ms, rr)
                    marked_rings[cam].extend(rings)
                    if is_found(mv[-1], truth):
                        found[cam] += 1
                        if plain_found:
                            dc, dr = difference(mv[-1], pv[-1])
                            big = largest[cam]
                            big[0] = max(big[0], dc)
                            big[1] = max(big[1], dr, key=abs)
                            if out_of_limits(dc, dr):
                                outside.append((seed, name, cam, dc, dr))
                    else:
                        misses.append((seed, name, cam, mv[-1].state, rings))
        for cam in CAMERAS:
            print(
                f"{distance} m camera {cam.upper()}: marked found {found[cam]}/{total}, "
                f"plain found {found_plain[cam]}/{total}"
            )
            print(
                f"  marked against plain (both found): largest centre difference "
                f"{largest[cam][0]:.2f} px (limit {CENTRE_LIMIT_PX:g} px), largest radius "
                f"difference {100.0 * largest[cam][1]:+.2f} % (limit {100.0 * RADIUS_LIMIT:g} %)"
            )
            print(f"  plain ball, all lit frames: {_ring_text(plain_rings[cam])}")
            print(f"  marked ball, all lit frames: {_ring_text(marked_rings[cam])}")
        for seed, name, cam, state, rings in misses:
            print(
                f"  missed: seed {seed} {name} camera {cam.upper()} ({state}): {_ring_text(rings)}"
            )
        for seed, name, cam, dc, dr in outside:
            print(
                f"  out of the limits: seed {seed} {name} camera {cam.upper()}: centre "
                f"{dc:.2f} px, radius {100.0 * dr:+.2f} %"
            )
        print(flush=True)


# --------------------------------------------------------------------------- the time


#: The drawn tee scene of the tests of the tee watcher (``tests/tee_scenes.py``): a 1280 x 800
#: frame, the zone, the ball radius and the ball position in the zone.
FRAME_H, FRAME_W = 800, 1280
ZONE = TeeZone(640.0, 420.0, 40.0)
BALL_R = 18
BALL_XY = (645.0, 417.0)


def tee_frame(seed: int, squares: bool) -> np.ndarray:
    """A stream frame of the drawn tee scene (``tests/tee_scenes.scene`` with a lit ball:
    mat 4 + 15, ball 10 + 150, a tee of 6 px below the ball, noise of 2 grey levels).
    ``squares``: also ten bright squares of ball size (32 px) with 30 small dark dots each
    (rough outlines) around the zone, as ``tests/test_teewatch_marked._rough_squares`` (the
    worst frame of review 2 of pull request #297)."""
    img = np.full((FRAME_H, FRAME_W), 19.0)
    x, y = BALL_XY
    cv2.rectangle(img, (round(x) - 3, round(y)), (round(x) + 3, round(y) + 45), 10.0 + 90.0, -1)
    centre = (round(x * 16), round(y * 16))
    cv2.circle(img, centre, BALL_R * 16, 160.0, -1, cv2.LINE_AA, 4)
    if squares:
        rng = np.random.default_rng(seed + 5)
        x0, y0 = round(ZONE.cx) - 150, round(ZONE.cy) - 150
        for k in range(10):
            sx, sy = x0 + 40 + 55 * (k % 5), y0 + 70 + 120 * (k // 5)
            cv2.rectangle(img, (sx - 16, sy - 16), (sx + 16, sy + 16), 150.0, -1)
            for _ in range(30):
                dot = (sx + int(rng.integers(-16, 17)), sy + int(rng.integers(-16, 17)))
                cv2.circle(img, dot, int(rng.integers(1, 4)), 8.0, -1)
    img += np.random.default_rng(seed).normal(0.0, 2.0, img.shape)
    return np.clip(np.rint(img), 0, 255).astype(np.uint8)


def _time_feed(frames: list[np.ndarray], ref: float | None, repeats: int) -> list[float]:
    """The time (ms) of ``TeeWatcher.feed`` for each frame in stream mode (no watch flashes):
    the minimum of ``repeats`` runs. ``ref``: the reference radius of the ball image (None: the
    radius range of the settings, 6 px to 60 px)."""
    refs = {} if ref is None else {"a": ref}
    config = TeeWatchConfig(zones={"a": ZONE}, ball_r_ref_px=refs, lit=False)  # type: ignore[dict-item]
    best = [math.inf] * len(frames)
    for _ in range(repeats):
        watcher = TeeWatcher(config)
        for k, frame in enumerate(frames):
            t0 = time.perf_counter()
            watcher.feed("a", 0.05 * k, frame, None)
            best[k] = min(best[k], (time.perf_counter() - t0) * 1000.0)
    return best


def run_time(rounds: int, repeats: int) -> None:
    rough = [tee_frame(seed, True) for seed in range(20)]
    tee = [tee_frame(seed, False) for seed in range(20)]
    cases = [
        ("rough squares, reference radius 18 px", rough, float(BALL_R)),
        ("rough squares, no reference radius", rough, None),
        ("tee scene, reference radius 18 px", tee, float(BALL_R)),
        ("tee scene, no reference radius", tee, None),
    ]
    for name, frames, ref in cases:
        medians, worst = [], []
        for _ in range(rounds):
            t = _time_feed(frames, ref, repeats)
            medians.append(float(np.median(t)))
            worst.append(max(t))
        print(
            f"{name}: median of the frames {np.median(medians):.2f} ms "
            f"(rounds {min(medians):.2f} to {max(medians):.2f}), "
            f"largest frame {np.median(worst):.2f} ms (rounds {min(worst):.2f} to {max(worst):.2f})"
        )


# --------------------------------------------------------------------------- a dot above the tee

#: The drawn ball on a tee of ``tests/test_teewatch_marked.py``: the ball (level 170) at this
#: position on a mat with noise (12, sigma 3), a tee of 0.3 R (at least 3 px) wide, 2.5 R long
#: below the centre (level 100). The dot of ``a1`` (5.5 mm) has a radius of 0.13 R.
DRAWN_XY = (150.3, 139.8)
DOT_R = 0.13
LOWER_ARC_DEG = (20.0, 160.0)


def _mat(size: int = 300, seed: int = 1) -> np.ndarray:
    return np.random.default_rng(seed).normal(12.0, 3.0, (size, size))


def _draw_tee(img: np.ndarray, r: float) -> None:
    half = max(1, round(0.15 * r))
    cv2.rectangle(img, (150 - half, 140), (150 + half, 140 + round(2.5 * r)), 100, -1)


def drawn_ball(r: float, marks: np.ndarray | None, tee: bool, albedo: float = 0.08) -> np.ndarray:
    """The drawn ball on a tee (``tee``), with the marks ``marks``: the share of each pixel of
    the box of the ball (2 r + 3 px square around ``DRAWN_XY``, from ``sphere_marks``) that is
    dark."""
    img = _mat()
    if tee:
        _draw_tee(img, r)
    cx, cy = DRAWN_XY
    cv2.circle(img, (round(cx * 16), round(cy * 16)), round(r * 16), 170.0, -1, cv2.LINE_AA, 4)
    if marks is not None:
        x0, y0 = math.floor(cx - r) - 1, math.floor(cy - r) - 1
        h, w = marks.shape
        box = img[y0 : y0 + h, x0 : x0 + w]
        dark = 12.0 + albedo * (170.0 - 12.0)
        inside = box > 0.5 * (170.0 + 12.0)  # only the pixels of the ball get a mark
        box[inside] = box[inside] * (1.0 - marks[inside]) + dark * marks[inside]
    return np.clip(np.rint(img), 0, 255).astype(np.uint8)


def sphere_marks(pattern, rot: np.ndarray, r: float, sub: int = 4) -> np.ndarray:
    """The marks of ``pattern`` (a ``BallPattern``) with the orientation ``rot`` (camera frame
    from ball frame), seen orthographically on the ball image of radius ``r`` at ``DRAWN_XY``:
    the dark share of each pixel of its box (``sub`` x ``sub`` samples for each pixel)."""
    cx, cy = DRAWN_XY
    x0, y0 = math.floor(cx - r) - 1, math.floor(cy - r) - 1
    size = math.ceil(2 * r) + 4
    offs = (np.arange(sub) + 0.5) / sub
    xs = x0 + (np.arange(size)[:, None] + offs[None, :]).ravel()
    ys = y0 + (np.arange(size)[:, None] + offs[None, :]).ravel()
    u = (xs[None, :] - cx) / r  # x right
    v = (ys[:, None] - cy) / r  # y down
    u, v = np.broadcast_arrays(u, v)
    rho2 = u * u + v * v
    inside = rho2 < 1.0
    n_cam = np.stack([u[inside], -v[inside], np.sqrt(1.0 - rho2[inside])], axis=1)
    n_ball = n_cam @ rot  # rot: ball to camera, thus camera to ball is rot.T
    hit = np.zeros(u.shape)
    hit[inside] = pattern.marked(n_ball, BALL_RADIUS_M)
    return hit.reshape(size, sub, size, sub).mean(axis=(1, 3))


def dot_in_lower_arc(marks: np.ndarray, r: float) -> bool:
    """True if a mark touches the outline of the ball image (the outer 0.1 r) between the
    angles ``LOWER_ARC_DEG`` (0 to the right, 90 down)."""
    cx, cy = DRAWN_XY
    x0, y0 = math.floor(cx - r) - 1, math.floor(cy - r) - 1
    h, w = marks.shape
    yy, xx = np.mgrid[y0 : y0 + h, x0 : x0 + w] + 0.5
    d = np.hypot(xx - cx, yy - cy)
    ang = np.degrees(np.arctan2(yy - cy, xx - cx))
    near = (d >= 0.9 * r) & (d <= r) & (ang >= LOWER_ARC_DEG[0]) & (ang <= LOWER_ARC_DEG[1])
    return bool((marks[near] > 0.5).any())


def drawn_found(img: np.ndarray, r: float) -> bool:
    spots = Fi.find_spots(img, 0.75 * r, 1.3 * r).spots
    return len(spots) == 1 and math.dist((spots[0].x, spots[0].y), DRAWN_XY) < 0.25 * r


def run_dots_drawn(radii: Sequence[float], count: int, seed: int) -> None:
    """Random orientations of ``a1`` (black ink) on the drawn ball on a tee, foreshortened (a
    sphere seen orthographically)."""
    pattern = F.make_pattern("a1", 0.08)
    rots = F.random_rotations(np.random.default_rng([seed, 301]), count)
    for r in radii:
        lost_tee = lost_free = arc = arc_lost = only_tee = 0
        for rot in rots:
            marks = sphere_marks(pattern, rot, r)
            with_tee = drawn_found(drawn_ball(r, marks, True), r)
            free = drawn_found(drawn_ball(r, marks, False), r)
            in_arc = dot_in_lower_arc(marks, r)
            lost_tee += not with_tee
            lost_free += not free
            arc += in_arc
            arc_lost += in_arc and not with_tee
            only_tee += free and not with_tee
        plain = drawn_found(drawn_ball(r, None, True), r)
        print(
            f"R {r:g} px: {count} orientations; lost on the tee {lost_tee}, lost without the "
            f"tee {lost_free}, lost only with the tee {only_tee}; a dot on the lower outline "
            f"({LOWER_ARC_DEG[0]:g} to {LOWER_ARC_DEG[1]:g} deg) {arc}, of these lost on the "
            f"tee {arc_lost}; plain ball on the tee found: {plain}",
            flush=True,
        )


def run_dots_single(radii: Sequence[float], insets: Sequence[float]) -> None:
    """One round dot of 0.13 R (not foreshortened) with its centre at ``inset`` x R, at the
    angles 20 to 160 degrees (step 5), as ``test_a_dot_on_the_lower_half_above_the_tee``."""
    angles = range(20, 161, 5)
    for r in radii:
        for inset in insets:
            lost, lost_free = [], []
            for a in angles:
                t = math.radians(a)
                for tee, out in ((True, lost), (False, lost_free)):
                    img = _mat()
                    if tee:
                        _draw_tee(img, r)
                    cx, cy = DRAWN_XY
                    cv2.circle(
                        img,
                        (round(cx * 16), round(cy * 16)),
                        round(r * 16),
                        170.0,
                        -1,
                        cv2.LINE_AA,
                        4,
                    )
                    dot = (
                        round((cx + inset * r * math.cos(t)) * 16),
                        round((cy + inset * r * math.sin(t)) * 16),
                    )
                    cv2.circle(
                        img,
                        dot,
                        max(16, round(DOT_R * r * 16)),
                        12.0 + 0.08 * 158.0,
                        -1,
                        cv2.LINE_AA,
                        4,
                    )
                    u8 = np.clip(np.rint(img), 0, 255).astype(np.uint8)
                    if not drawn_found(u8, r):
                        out.append(a)
            print(
                f"R {r:g} px, dot centre at {inset:g} R: lost on the tee at {len(lost)} of "
                f"{len(angles)} angles {lost}; without the tee {len(lost_free)}",
                flush=True,
            )


def run_dots_rendered(seeds: Sequence[int], count: int) -> None:
    """The rendered scenes ``tee`` of the study with ``count`` random orientations of ``a1``
    (black ink) for each seed: the found count of the marked ball against the plain ball, and
    whether the tee joins the bright region of the ball (only then the dent of the tee exists)."""
    base = F.make_pattern("a1", 0.08)
    for distance in F.DISTANCES_M:
        unit = F.make_unit(distance)
        di = F.DISTANCES_M.index(distance)
        for cam in CAMERAS:
            pv, ps, truth, rr = lit_frames(unit, unit.tee_plain[cam], cam, (0, di, 9999))  # type: ignore[index]
            joined = _tee_joins(ps[-1], *rr)
            print(
                f"{distance} m camera {cam.upper()}: "
                f"the tee joins the region of the plain ball: {joined}"
            )
        lost = {c: 0 for c in CAMERAS}
        total = 0
        for seed in seeds:
            for oi, (name, rot) in enumerate(F.orientation_set(base, seed, count, False)):
                electrons = F.marked_tee(unit, F.with_orientation(base, rot))
                total += 1
                for cam in CAMERAS:
                    key = (seed, di, oi)
                    mv, ms, truth, rr = lit_frames(unit, electrons[cam], cam, key)
                    if not is_found(mv[-1], truth):
                        pv, _, _, _ = lit_frames(unit, unit.tee_plain[cam], cam, key)  # type: ignore[index]
                        if is_found(pv[-1], truth):
                            lost[cam] += 1
                            print(
                                f"  lost: seed {seed} {name} camera {cam.upper()} ({mv[-1].state})"
                            )
        for cam in CAMERAS:
            print(
                f"{distance} m camera {cam.upper()}: {lost[cam]} of {total} scenes lost "
                "(marked lost, plain found)"
            )
        print(flush=True)


def _tee_joins(search: np.ndarray, r_min: float, r_max: float) -> bool | None:
    """True if the bright region of the ball (the first spot of the finder in the searched
    image) reaches more than 1.6 x the spot radius below its centre: the tee is part of the
    region (the half-level radius is up to 22 % less than the true radius). None: no spot."""
    found = Fi.find_spots(search, r_min, r_max)
    if not found.spots:
        return None
    s = found.spots[0]
    mask = (cv2.blur(search, (Fi.TEE_BLUR_PX, Fi.TEE_BLUR_PX)) >= found.threshold).astype(np.uint8)
    _, labels = cv2.connectedComponents(mask, connectivity=8)
    label = labels[round(s.y), round(s.x)]
    if label == 0:
        return None
    rows = np.flatnonzero((labels == label).any(axis=1))
    return bool(rows.max() > s.y + 1.6 * s.r)


# --------------------------------------------------------------------------- the command


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m flopshot.synth.study.marking.tee_finder")
    sub = parser.add_subparsers(dest="command", required=True)
    rings = sub.add_parser("rings", help="found counts and the ring test (issue #300)")
    rings.add_argument("--seeds", default=",".join(map(str, DEFAULT_SEEDS)))
    rings.add_argument("--albedo", type=float, default=0.08)
    rings.add_argument("--count", type=int, default=8, help="random orientations for each seed")
    timing = sub.add_parser("time", help="the time of the worst frame (issue #300)")
    timing.add_argument("--rounds", type=int, default=5)
    timing.add_argument("--repeats", type=int, default=3)
    dots = sub.add_parser("dots", help="a dot on the lower outline above the tee (issue #301)")
    dots.add_argument("--part", choices=("single", "drawn", "rendered"), default="drawn")
    dots.add_argument("--radii", default="18,30,40,50")
    dots.add_argument("--insets", default="0.9,0.95,1.0")
    dots.add_argument("--count", type=int, default=500, help="random orientations")
    dots.add_argument("--seed", type=int, default=1)
    dots.add_argument("--seeds", default=",".join(map(str, DEFAULT_SEEDS)))
    args = parser.parse_args(argv)
    if args.command == "rings":
        run_rings([int(s) for s in args.seeds.split(",")], args.albedo, args.count)
    elif args.command == "time":
        run_time(args.rounds, args.repeats)
    elif args.part == "single":
        run_dots_single(_floats(args.radii), _floats(args.insets))
    elif args.part == "drawn":
        run_dots_drawn(_floats(args.radii), args.count, args.seed)
    else:
        run_dots_rendered([int(s) for s in args.seeds.split(",")], args.count)
    return 0


def _floats(text: str) -> list[float]:
    return [float(v) for v in text.split(",")]


if __name__ == "__main__":
    raise SystemExit(main())
