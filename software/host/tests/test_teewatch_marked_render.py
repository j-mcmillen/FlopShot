"""Tee watcher: rendered balls with the dot pattern ``a1`` (issue #135).

The scenes of the marking study (``flopshot.synth.study.marking.fragment``, scene ``tee``):
the ball at rest on the tee at 0.5 m and 0.7 m, cameras A and B, watch frames with a watch
flash on each second frame, the 8 random orientations of seed 102. The tee watcher gets the
frames as ``fragment.tee_results`` gives them, and the radius range of the true radius. The
same scene with a plain ball and the same noise is the reference.

Before this change the tee watcher found 0 % of these balls with black ink (mark albedo
0.08), 0 % to 38 % at albedo 0.3 and 69 % to 75 % at 0.5 (ball-marking-pattern.md, 9.2).

The limits (capture-app-design.md, the tee watcher): the found share is 100 %; the centre of
a marked ball is within ``CENTRE_LIMIT_PX`` of the centre of the plain ball; its radius is
within ``RADIUS_LIMIT`` of the radius of the plain ball. The largest values of the build run
were 0.97 px and -1.7 % (8 random orientations x 2 cameras x 2 distances x 3 mark albedos),
and 1.31 px and -2.0 % for the worst orientations.
"""

from __future__ import annotations

import math
from functools import lru_cache

import numpy as np
import pytest

from flopshot.synth.camera import CAMERAS
from flopshot.synth.render import expose
from flopshot.synth.study.marking import fragment as F
from flopshot.teewatch import TeeWatchConfig, TeeWatcher, TeeZone

CENTRE_LIMIT_PX = 1.5
RADIUS_LIMIT = 0.025  # fraction of the radius of the plain ball
SEED = 102


@lru_cache(maxsize=2)
def tee_unit(distance_m: float) -> F.Unit:
    """The unit of the fragment run at one distance (its renders use the cache of the rendered
    frames of the tests)."""
    return F.make_unit(distance_m)


def watch_views(unit: F.Unit, electrons: np.ndarray, cam: str, key: tuple[int, ...]):
    """The views of the lit frames of ``fragment.TEE_FRAMES`` watch frames (as
    ``fragment.tee_results``), and the true centre and radius in the cropped image.
    ``electrons``: the lit watch frame of the camera, full image."""
    tee = unit.tee[cam]
    x0, y0, _, _ = tee.crop
    p = tee.projection
    r = p.outline_r_px
    zone = TeeZone(p.outline_x_px - x0, p.outline_y_px - y0, F.TEE_ZONE_FRACTION * r)
    watcher = TeeWatcher(TeeWatchConfig(zones={cam: zone}, ball_r_ref_px={cam: r}))  # type: ignore[dict-item]
    lit_e = F.crop(electrons, tee.crop)
    dark_e = np.zeros_like(lit_e)
    sensor = unit.rig.sensor(cam)  # type: ignore[arg-type]
    period_s = (1_000_000 // F.WATCH_HZ) * 1e-6
    views = []
    for i in range(F.TEE_FRAMES):
        lit = i % F.WATCH_FLASH_DIV == 0
        rng = np.random.default_rng([*key, 1, CAMERAS.index(cam), i])  # type: ignore[arg-type]
        v = watcher.feed(cam, i * period_s, expose(lit_e if lit else dark_e, sensor, rng), lit)  # type: ignore[arg-type]
        if lit:
            views.append(v)
    assert views
    return views, (p.outline_x_px - x0, p.outline_y_px - y0, r)


def watch(unit: F.Unit, electrons: np.ndarray, cam: str, key: tuple[int, ...]):
    """(found, the view of the last lit frame); see ``watch_views``."""
    views, (tx, ty, r) = watch_views(unit, electrons, cam, key)
    view = views[-1]
    found = (
        view.state == "still"
        and view.ball is not None
        and math.dist((view.ball.x, view.ball.y), (tx, ty)) <= F.MATCH_FRACTION * r
    )
    return found, view


@lru_cache(maxsize=64)
def plain_view(distance_m: float, cam: str, key: tuple[int, ...]):
    unit = tee_unit(distance_m)
    return watch(unit, unit.tee_plain[cam], cam, key)  # type: ignore[index]


def marked_rows(
    distance_m: float, albedo: float, worst: bool = False, seed: int = SEED
) -> list[tuple]:
    """(orientation, camera, found, view, plain view) of each scene."""
    unit = tee_unit(distance_m)
    base = F.make_pattern("a1", albedo)
    di = F.DISTANCES_M.index(distance_m)
    items = F.orientation_set(base, seed, 0 if worst else 8, worst)
    rows = []
    for oi, (name, rot) in enumerate(items, start=8 if worst else 0):
        r0 = F.rest_orientation(unit, rot) if worst else rot
        electrons = F.marked_tee(unit, F.with_orientation(base, r0))
        for cam in CAMERAS:
            key = (seed, di, oi)
            found, view = watch(unit, electrons[cam], cam, key)
            plain_found, plain = plain_view(distance_m, cam, key)
            assert plain_found, (name, cam)  # the reference
            rows.append((name, cam, found, view, plain))
    return rows


def check_limits(rows: list[tuple]) -> None:
    for name, cam, _, view, plain in rows:
        m, p = view.ball, plain.ball
        assert math.dist((m.x, m.y), (p.x, p.y)) <= CENTRE_LIMIT_PX, (name, cam)
        assert abs(m.r - p.r) <= RADIUS_LIMIT * p.r, (name, cam)


@pytest.mark.parametrize("albedo", [0.08, 0.3, 0.5])
@pytest.mark.parametrize("distance_m", [0.5, 0.7])
def test_the_tee_watcher_finds_the_marked_ball(distance_m: float, albedo: float) -> None:
    rows = marked_rows(distance_m, albedo)
    assert len(rows) == 16
    missed = [(name, cam, view.state) for name, cam, found, view, _ in rows if not found]
    assert missed == []
    check_limits(rows)


@pytest.mark.parametrize("distance_m", [0.5, 0.7])
def test_the_worst_orientations_with_black_ink(distance_m: float) -> None:
    """The 3 worst orientations of ``fragment.worst_orientations`` (the most mark area in the
    centre, the smallest largest bright piece, the most mark area on the outline), black ink
    (the worst orientations of the fragment run are those of black ink also for the other mark
    albedos)."""
    rows = marked_rows(distance_m, 0.08, worst=True)
    assert len(rows) == 6
    assert all(found for _, _, found, _, _ in rows)
    check_limits(rows)


#: Finding 1 of review 2: seed 7 of the random orientations. Camera B at 0.5 m misses the
#: marked ball in these orientations (capture-app-design.md, 18.5): the lit part of the ball is
#: narrower than high, and the dark part of the ring of the plain ball is only 0.805 (the limit
#: is 0.8); the marked ball, with some edge pixels below the threshold, gets 0.797 in most
#: frames. A change of the finder that finds them changes this set.
OTHER_SEED = 7
OTHER_SEED_MISSES = {(0.5, "random-05", "b"), (0.5, "random-06", "b")}


@pytest.mark.parametrize("distance_m", [0.5, 0.7])
def test_another_seed_of_orientations(distance_m: float) -> None:
    rows = marked_rows(distance_m, 0.08, seed=OTHER_SEED)
    assert len(rows) == 16
    missed = {(distance_m, name, cam) for name, cam, found, _, _ in rows if not found}
    assert missed == {m for m in OTHER_SEED_MISSES if m[0] == distance_m}
    check_limits([row for row in rows if row[2]])


def test_the_centre_of_a_marked_ball_is_stable() -> None:
    """Finding 4 of review 2: the centre of the marked ball over the 13 lit frames of one scene
    (seed 7, random-00, camera A, 0.5 m, black ink). The distance transform of the filled
    region had a long plateau, and its maximum moved by 1.5 px between frames with the noise;
    the spot is now the disc around the centre of the plateau. The watcher needs a stable
    centre for ``still_px``."""
    unit = tee_unit(0.5)
    base = F.make_pattern("a1", 0.08)
    _, rot = F.orientation_set(base, OTHER_SEED, 8, False)[0]
    electrons = F.marked_tee(unit, F.with_orientation(base, rot))
    key = (OTHER_SEED, F.DISTANCES_M.index(0.5), 0)

    def spread(views: list) -> float:
        xy = np.array([(v.ball.x, v.ball.y) for v in views if v.ball is not None])
        assert len(xy) == len(views)
        return float(np.hypot(*(xy - xy.mean(axis=0)).T).max())

    marked, _ = watch_views(unit, electrons["a"], "a", key)
    plain, _ = watch_views(unit, unit.tee_plain["a"], "a", key)
    assert spread(plain) <= 0.1  # measured 0.02 px
    assert spread(marked) <= 0.5  # measured 0.18 px (1.46 px before the plateau)
