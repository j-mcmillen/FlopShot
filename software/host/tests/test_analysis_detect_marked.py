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


Result = tuple[bool, float | None, float | None]


@lru_cache(maxsize=8)
def _all_results(distance_m: float, albedo: float) -> tuple[tuple[Result, ...], tuple[Result, ...]]:
    """(found, centre error, radius error) of each flight image and of each ball at rest of the
    random orientations ``0`` to ``ORIENTATIONS - 1``, both cameras."""
    unit = _unit(distance_m)
    base = fragment.make_pattern("a1", albedo)
    rots = fragment.random_rotations(np.random.default_rng([SEED, 1]), 8)[:ORIENTATIONS]
    flight: list[Result] = []
    rest: list[Result] = []
    for oi, rot in enumerate(rots):
        pattern = fragment.with_orientation(base, rot)
        key = [SEED, _distance_index(distance_m), oi]
        frames = _frames(distance_m, fragment.marked_shot(unit, pattern), key)
        for cam in fragment.CAMERAS:
            balls = _balls(distance_m, cam, frames[cam])
            for _, p in unit.flight_images(cam):
                found, ce, re, _ = fragment.match(balls, p)
                flight.append((found, ce, re))
            found, ce, re, _ = fragment.match(balls, unit.truth.at_rest_images[cam])
            rest.append((found, ce, re))
    return tuple(flight), tuple(rest)


def _random_results(distance_m: float, albedo: float) -> tuple[Result, ...]:
    return _all_results(distance_m, albedo)[0]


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


@pytest.mark.parametrize("distance_m", [0.5, 0.7])
def test_the_ball_at_rest_of_a_black_a1_ball_is_found(distance_m: float) -> None:
    # The ball at rest (the analysis and the first labels of the labelling tool use the same
    # detector). Detector 1.6.1: 81 % / 69 % on the 8 orientations of the fragment run (the
    # same cause as in flight); here 6 of 8 at 0.5 m and 5 of 8 at 0.7 m.
    res = _all_results(distance_m, 0.08)[1]
    assert len(res) == 2 * ORIENTATIONS
    assert all(r[0] for r in res)
    assert max(r[1] for r in res if r[1] is not None) <= 2.0 * DESIGN_PX


def test_step_4_moves_the_edge_of_a_line_across_a_mark_to_the_outline() -> None:
    # Review of pull request #297, finding F3: the gain of step 4 (``mark_edge_index``), black ink,
    # 0.5 m, the flight images of this module. Measured: the largest radius error 0.100 px and the
    # largest centre error 0.209 px; with step 4 turned off 0.269 px and 0.308 px (and 27 of 28
    # found). The limits are between the two.
    found = [r for r in _random_results(0.5, 0.08) if r[0]]
    assert max(abs(r[2]) for r in found) <= 0.18
    assert max(r[1] for r in found) <= 0.27


def test_the_mark_mask_of_step_6a_makes_the_refined_circle_better() -> None:
    # Review of pull request #297, finding F3: the gain of the mask of the dark pixels of marks in
    # step 6a (``mark_pixels``), black ink, 0.5 m, the flight images of this module. Measured: the
    # median centre error 0.070 px and the largest radius error 0.100 px; with the mask turned off
    # 0.101 px and 0.162 px. The limits are between the two.
    found = [r for r in _random_results(0.5, 0.08) if r[0]]
    assert float(np.median([r[1] for r in found])) <= 0.085
    assert max(abs(r[2]) for r in found) <= 0.13


@pytest.mark.parametrize("distance_m", [0.5, 0.7])
def test_the_flight_images_of_a_grey_a1_ball_are_found(distance_m: float) -> None:
    # Mark albedo 0.3 (a dark grey ink). Detector 1.6.1: 62 % / 56 %.
    res = _random_results(distance_m, 0.3)
    found = [r for r in res if r[0]]
    assert len(found) >= 0.95 * len(res)
    assert float(np.median([r[1] for r in found])) <= DESIGN_PX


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


# --- A plain ball: the new steps must not make it worse -----------------------------------------

#: A plain shot of the study profile ``study-7`` at 0.5 m with 2 flashes on the ball at rest (a
#: saturated ball at rest in camera B). These are the values of record 2 of the session
#: ``full-irons``, ``study-7``, 0.5 m of the Vision 4 benchmark (section 12.5.2 of
#: vision-design.md; the same frames). Rendered here (``core_set.build``, with the cache of the
#: rendered frames): no core set scene shows the fault, and the test adds no data file.
SATURATED_REST_SHOT = {
    "profile": "study-7",
    "distance_m": 0.5,
    "speed_mps": 34.3741189254179,
    "vla_deg": 14.92642543528682,
    "hla_deg": 3.616912868225122,
    "phase": 0.0855,
    "seed": 1466936350,
}


def test_the_saturated_plain_ball_at_rest_keeps_its_refined_circle() -> None:
    # Review of pull request #297, finding F1. The circle of step 5 of this ball at rest (camera B)
    # has an RMS of 3.4 px. Step 5a removes the points inside it (RMS 0.6 px), the refinements from
    # both circles are refused (fit ratio 4.7 and 3.8), and the first version of 1.7.0 then gave the
    # circle of step 5a without a refinement: 1.63 px wrong. The strict gate is on the RMS of the
    # circle of step 5, thus that circle is not given, and step 10 finds the ball as detector 1.6.1
    # did: refined, 0.12 px.
    import core_set

    from flopshot.analysis.calibration import ball_radius_range_px
    from flopshot.analysis.detect import DetectContext
    from flopshot.synth.calibration import (
        synthetic_camera_calibration,
        synthetic_session_calibration,
    )

    built = core_set.build("shot", SATURATED_REST_SHOT)
    setup = core_set.shot_setup(SATURATED_REST_SHOT)
    cams = synthetic_camera_calibration(setup.rig)
    session = synthetic_session_calibration(setup.geometry, setup.rig)
    lo, hi = ball_radius_range_px(session, cams, "b")
    context = DetectContext("b", 0, built.truth["flashes"], lo, hi, camera_model=cams.cameras["b"])
    image = built.images["b"]
    rest = built.truth["cameras"]["b"]["at_rest"]
    det = ClassicDetector().detect(image, context)
    near = [b for b in det.balls if math.hypot(b.x - rest["x"], b.y - rest["y"]) < 0.25 * rest["r"]]
    assert len(near) == 1
    ball = near[0]
    assert ball.saturated_fraction > 0.1  # the case of the finding: a saturated ball
    assert ball.refined
    assert math.hypot(ball.x - rest["x"], ball.y - rest["y"]) <= 0.25


def test_a_value_error_of_step_5a_keeps_the_circle_of_step_5(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Review of pull request #297, finding F7: the fit of step 5a is in its own ``try``.
    from flopshot.analysis.detect import DetectContext, classic, find_regions

    image = _disc_with_dot(False)
    context = DetectContext("a", 0, 1, 30.0, 50.0)
    search = find_regions(image, context)
    region = max(search.regions, key=lambda r: r.area_px)
    good = classic._edge_circle(image, region, context, search)
    assert good is not None

    def fails(*args: object) -> None:
        raise ValueError("the points are all at one position")

    monkeypatch.setattr(classic, "_fit_without_inner_points", fails)
    got = classic._edge_circle(image, region, context, search)
    assert got is not None
    assert (got.fit.x, got.fit.y, got.fit.r) == (good.fit.x, good.fit.y, good.fit.r)
    assert got.other is None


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


def test_the_edge_of_a_line_across_a_dark_dot_is_the_outline() -> None:
    # A disc of r = 60 px lit from the left (the right side is dark, its outline a soft edge of
    # 2 px) with a dark dot 25 px to 35 px right of the centre. With the arguments of 1.6.1 the
    # edge of the line at angle 0 is the near edge of the dot (its gradient is larger than the
    # gradient of the soft outline); with ``inside`` it is the outline.
    h = w = 200
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float64)
    d = np.hypot(xx - 100.0, yy - 100.0)
    shade = 1.0 - 0.7 * (xx - 40.0) / 120.0
    img = 15.0 + 180.0 * np.clip((60.0 - d) / 2.0, 0.0, 1.0) * shade
    img = np.where(np.hypot(xx - 130.0, yy - 100.0) <= 5.0, 20.0, img)
    img = img + np.random.default_rng(4).normal(0.0, 1.0, img.shape)
    img = np.clip(img, 0, 255).astype(np.uint8)
    inside = d <= 60.0
    old = edge_points(img, 100.0, 100.0, 60.0, min_gradient=6.0)
    new = edge_points(img, 100.0, 100.0, 60.0, min_gradient=6.0, inside=inside)
    assert old.angles[0] == new.angles[0] == 0.0
    assert old.points[0, 0] - 100.0 == pytest.approx(25.0, abs=1.0)
    assert new.points[0, 0] - 100.0 == pytest.approx(59.0, abs=1.5)
    # The 3 lines that cross the dot move to the outline; the others keep their point of 1.6.1.
    assert np.array_equal(old.angles, new.angles)
    crosses = np.abs((old.angles + math.pi) % (2.0 * math.pi) - math.pi) < 0.15
    assert np.count_nonzero(crosses) == 3
    assert np.all(np.hypot(*(new.points[crosses] - 100.0).T) > 58.0)
    assert np.array_equal(old.points[~crosses], new.points[~crosses])


def test_the_dark_pixels_of_a_mark_are_found_and_a_plain_disc_has_none() -> None:
    from flopshot.analysis.detect.classic import mark_pixels

    assert mark_pixels(_disc_with_dot(False), 80.0, 80.0, 40.0, 15.0) is None
    img = _disc_with_dot(False).astype(np.float64)
    yy, xx = np.mgrid[0 : img.shape[0], 0 : img.shape[1]]
    for cx, cy in ((70.0, 70.0), (95.0, 85.0), (75.0, 100.0)):
        img[np.hypot(xx - cx, yy - cy) <= 5.0] = 20.0
    got = mark_pixels(img.astype(np.uint8), 80.0, 80.0, 40.0, 15.0)
    assert got is not None
    x0, y0, dark = got
    for cx, cy in ((70, 70), (95, 85), (75, 100)):
        assert dark[cy - y0, cx - x0]
    assert not dark[80 - y0, 80 - x0]
