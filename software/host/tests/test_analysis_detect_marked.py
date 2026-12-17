"""The first detector of the analysis and a ball with dark marks (issue #295).

The recommended pattern ``a1`` (24 dots of the ball marking jig, ball-marking-pattern.md section
2) in black ink (mark albedo 0.08) is the hard case: detector 1.6.1 found only 25 % / 29 % of
its flight images at 0.5 m / 0.7 m (ball-marking-pattern.md section 9). The edge of a dark dot
was the maximum of the falling gradient on a radial line, the circle fit of step 5 then had a
large RMS, and the gate of step 6 refused the circle.

The frames are those of the fragment run of the marking study
(``flopshot.synth.study.marking.fragment``): the same unit, the same shot, the same
orientations (seed 102) and the same noise keys. Thus a number of these tests is a number of
the fragment run. The renders use the cache on the disk (``render_cache.py``).

A finder found the ball if one of its results is within 0.25 x the true radius of the true
centre (``fragment.match``). The design value of the centre error is 0.25 px
(vision-design.md section 7.3; ball-marking-pattern.md section 5.4).
"""

from __future__ import annotations

import math
from functools import lru_cache

import numpy as np
import pytest

from flopshot.analysis.detect import ClassicDetector
from flopshot.analysis.detect.classic import EDGE_MIN_GRADIENT, EDGE_RAYS, edge_points
from flopshot.synth.render import expose
from flopshot.synth.study.marking import fragment

SEED = 102
#: The random orientations of the fragment run that these tests use (the first ones of the 8).
ORIENTATIONS = 4
#: The design value of the centre error (px).
DESIGN_PX = 0.25


@lru_cache(maxsize=2)
def _unit(distance_m: float) -> fragment.Unit:
    return fragment.make_unit(distance_m)


def _distance_index(distance_m: float) -> int:
    return fragment.DISTANCES_M.index(distance_m)


def _frames(
    distance_m: float, electrons: dict[str, np.ndarray], key: list[int]
) -> dict[str, np.ndarray]:
    """The 8-bit frames of the two cameras, with the noise of ``fragment.shot_results``."""
    unit = _unit(distance_m)
    out = {}
    for ci, cam in enumerate(fragment.CAMERAS):
        rng = np.random.default_rng([*map(int, key), 0, ci])
        out[cam] = expose(electrons[cam], unit.rig.sensor(cam), rng)
    return out


def _balls(distance_m: float, cam: str, image: np.ndarray) -> list[tuple[float, float, float]]:
    context = fragment.classic_context(_unit(distance_m), cam)
    det = ClassicDetector().detect(image, context)
    return [(b.x, b.y, b.r) for b in det.balls]


@lru_cache(maxsize=8)
def _random_results(
    distance_m: float, albedo: float
) -> tuple[tuple[bool, float | None, float | None], ...]:
    """(found, centre error, radius error) of each flight image of the random orientations
    ``0`` to ``ORIENTATIONS - 1``, both cameras."""
    unit = _unit(distance_m)
    base = fragment.make_pattern("a1", albedo)
    rots = fragment.random_rotations(np.random.default_rng([SEED, 1]), 8)[:ORIENTATIONS]
    out = []
    for oi, rot in enumerate(rots):
        pattern = fragment.with_orientation(base, rot)
        key = [SEED, _distance_index(distance_m), oi]
        frames = _frames(distance_m, fragment.marked_shot(unit, pattern), key)
        for cam in fragment.CAMERAS:
            balls = _balls(distance_m, cam, frames[cam])
            for _, p in unit.flight_images(cam):
                found, ce, re, _ = fragment.match(balls, p)
                out.append((found, ce, re))
    return tuple(out)


@pytest.mark.xfail(strict=True, reason="issue #295: detector 1.6.1 refuses the circle")
@pytest.mark.parametrize("distance_m", [0.5, 0.7])
def test_the_flight_images_of_a_black_a1_ball_are_found(distance_m: float) -> None:
    # Detector 1.6.1: 25 % / 29 % on the 8 orientations of the fragment run.
    res = _random_results(distance_m, 0.08)
    found = [r for r in res if r[0]]
    assert len(res) >= 28
    assert len(found) >= 0.95 * len(res)
    centre = [r[1] for r in found]
    radius = [abs(r[2]) for r in found]
    assert float(np.median(centre)) <= DESIGN_PX
    assert max(centre) <= 2.0 * DESIGN_PX
    assert max(radius) <= 2.0 * DESIGN_PX


@pytest.mark.xfail(strict=True, reason="issue #295: detector 1.6.1 refuses the circle")
@pytest.mark.parametrize("distance_m", [0.5, 0.7])
def test_the_flight_images_of_a_grey_a1_ball_are_found(distance_m: float) -> None:
    # Mark albedo 0.3 (a dark grey ink). Detector 1.6.1: 62 % / 56 %.
    res = _random_results(distance_m, 0.3)
    found = [r for r in res if r[0]]
    assert len(found) >= 0.95 * len(res)
    assert float(np.median([r[1] for r in found])) <= DESIGN_PX


@pytest.mark.xfail(strict=True, reason="issue #295: detector 1.6.1 refuses the circle")
def test_the_worst_orientations_of_a_black_a1_ball_are_found() -> None:
    # The 3 worst orientations of the fragment run (the most mark area in the centre, the
    # smallest bright piece, the most mark area on the outline), each in the flight image
    # ``fragment.FLIGHT_WORST_IMAGE``, 0.5 m, both cameras. Detector 1.6.1: 1 of 6.
    distance_m = 0.5
    unit = _unit(distance_m)
    base = fragment.make_pattern("a1", 0.08)
    worst = fragment.worst_orientations(base, SEED)
    found = 0
    total = 0
    for k, rot in enumerate(worst.values()):
        r0f = fragment.flight_orientation(unit, base, rot, fragment.FLIGHT_WORST_IMAGE)
        electrons = fragment.marked_shot(unit, fragment.with_orientation(base, r0f))
        # The noise key of the fragment run: the worst orientations follow its 8 random ones.
        key = [SEED, _distance_index(distance_m), 8 + k, 1]
        frames = _frames(distance_m, electrons, key)
        for cam in fragment.CAMERAS:
            balls = _balls(distance_m, cam, frames[cam])
            for i, p in unit.flight_images(cam):
                if i != fragment.FLIGHT_WORST_IMAGE:
                    continue
                total += 1
                ok, ce, _, _ = fragment.match(balls, p)
                if ok:
                    assert ce is not None and ce <= 2.0 * DESIGN_PX
                    found += 1
    assert total == 6
    assert found >= 5


# --- edge_points: the behaviour of the fixture solver does not change -------------------------


def _edge_points_1_6_1(image, x, y, r, rays=EDGE_RAYS, min_gradient=EDGE_MIN_GRADIENT):
    """A copy of ``edge_points`` of detector 1.6.1 (the reference of the bit-for-bit test)."""
    import cv2

    img = np.asarray(image, dtype=np.float32)
    angles = np.linspace(0.0, 2.0 * math.pi, rays, endpoint=False)
    s = np.arange(0.4 * r, 1.6 * r, 0.25)
    ca, sa = np.cos(angles), np.sin(angles)
    mx = np.asarray(x + np.outer(ca, s), dtype=np.float32)
    my = np.asarray(y + np.outer(sa, s), dtype=np.float32)
    prof = cv2.remap(img, mx, my, cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    grad = -np.gradient(prof.astype(np.float64), 0.25, axis=1)
    i = np.argmax(grad[:, 1:-1], axis=1) + 1
    rows = np.arange(rays)
    g0, g1, g2 = grad[rows, i - 1], grad[rows, i], grad[rows, i + 1]
    den = g0 - 2.0 * g1 + g2
    safe = np.where(den < 0.0, den, -1.0)
    off = np.where(den < 0.0, 0.5 * (g0 - g2) / safe, 0.0)
    rr = s[i] + off * 0.25
    keep = g1 > min_gradient
    pts = np.stack([x + rr * ca, y + rr * sa], axis=1)
    return pts[keep], g1[keep], angles[keep]


def _disc_with_dot(dot: bool) -> np.ndarray:
    """A shaded disc (r = 40 px) on a dark background, with a dark dot near its right edge."""
    h = w = 160
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float64)
    d = np.hypot(xx - 80.0, yy - 80.0)
    img = 15.0 + 180.0 * np.clip(40.0 - d, 0.0, 1.0) * (1.0 - 0.3 * (xx - 40.0) / 80.0)
    if dot:
        img = np.where(np.hypot(xx - 108.0, yy - 80.0) <= 5.0, 20.0, img)
    img = img + np.random.default_rng(3).normal(0.0, 1.5, img.shape)
    return np.clip(img, 0, 255).astype(np.uint8)


@pytest.mark.parametrize("rays", [64, 128])
def test_edge_points_with_the_arguments_of_1_6_1_give_the_same_points(rays: int) -> None:
    # Shared interface 1 of #295: the fixture solver calls ``edge_points`` with the arguments of
    # detector 1.6.1 and must get the same points, bit for bit.
    for dot in (False, True):
        img = _disc_with_dot(dot)
        for x, y, r in ((80.0, 80.0, 40.0), (81.3, 79.2, 37.5)):
            ref = _edge_points_1_6_1(img, x, y, r, rays=rays, min_gradient=6.0)
            got = edge_points(img, x, y, r, rays=rays, min_gradient=6.0)
            assert np.array_equal(got.points, ref[0])
            assert np.array_equal(got.gradients, ref[1])
            assert np.array_equal(got.angles, ref[2])
