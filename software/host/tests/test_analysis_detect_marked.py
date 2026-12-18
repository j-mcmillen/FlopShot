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


# --- The saturated marked ball at rest (issue #302) ---------------------------------------------

#: The limit of the error of a circle that the detector gives (vision-design.md section 7.3,
#: step 7; issue #302).
LIMIT_PX = 1.0


@lru_cache(maxsize=4)
def _stress_shot(seed: int, albedo: float, orientation: int):
    """A shot of the stress set (``flopshot.synth.study.marking.stress``: the strobe 2.5 times,
    0.5 m): the unit and the frames of the two cameras."""
    from flopshot.synth.study.marking import stress

    return stress.shot(0.5, seed, albedo, orientation)


def _rest_balls(seed: int, albedo: float, orientation: int, cam: str):
    unit, images = _stress_shot(seed, albedo, orientation)
    det = ClassicDetector().detect(images[cam], fragment.classic_context(unit, cam))
    t = unit.truth.at_rest_images[cam]
    near = [
        b
        for b in det.balls
        if math.hypot(b.x - t.outline_x_px, b.y - t.outline_y_px) < 0.25 * t.outline_r_px
    ]
    return near, t


@pytest.mark.parametrize(
    ("seed", "albedo", "orientation", "cam"),
    [
        # Detector 1.7.0 (and 1.6.1): the circle of step 5 without a refinement, 2.05 px wrong
        # with an uncertainty of 1.17 px (the refinement had a fit ratio of 4.1).
        (8, 0.08, 5, "a"),
        # 1.7.0: a circle of step 10, 5.5 px wrong (the refinement of the circle of step 5 had a
        # fit ratio of 3.08).
        (7, 0.5, 1, "b"),
        # 1.7.0: a circle of step 10, 3.3 px wrong (the refined circle of step 5: 0.02 px).
        (8, 0.08, 3, "b"),
    ],
)
def test_the_saturated_marked_ball_at_rest_is_refined_and_within_the_limit(
    seed: int, albedo: float, orientation: int, cam: str
) -> None:
    from flopshot.analysis.detect.classic import SATURATED_FIT_FRACTION

    near, t = _rest_balls(seed, albedo, orientation, cam)
    assert len(near) == 1
    ball = near[0]
    assert ball.saturated_fraction >= SATURATED_FIT_FRACTION  # the case of the issue
    assert ball.refined
    error = math.hypot(ball.x - t.outline_x_px, ball.y - t.outline_y_px)
    assert error <= LIMIT_PX
    assert error <= 2.0 * ball.centre_sigma_px  # the uncertainty covers the error
    assert abs(ball.r - t.outline_r_px) <= LIMIT_PX


@pytest.mark.parametrize(
    ("seed", "albedo", "orientation", "key"),
    [
        # Detector 1.8.0 of commit 2ec4d8d: a circle of step 10, 10.5 px and 5.8 px wrong (the
        # rule of step 10 compared distances near the separation of step 10). A GitHub runner
        # gave the 5.5 px circle of (7, 0.5, 1) without a change of the frame.
        (7, 0.5, 2, (53, 10, 99)),
        (7, 0.3, 4, (33, 8, 99)),
        # The first run of the test of ``_replace_same_image`` moves 0.47 x the distance; the
        # second run 1.0 x (the limit 0.5).
        (8, 0.3, 5, (47, 8, 99)),
    ],
)
def test_the_saturated_marked_ball_at_rest_with_a_small_change_of_the_frame(
    seed: int, albedo: float, orientation: int, key: tuple[int, int, int]
) -> None:
    # +1 or -1 grey level on 5 % of the pixels of a box of 2.5 r around the ball at rest, camera
    # B: the decision of step 10 must not depend on the last bits of the frame.
    unit, images = _stress_shot(seed, albedo, orientation)
    t = unit.truth.at_rest_images["b"]
    r = t.outline_r_px
    image = images["b"].copy()
    x0, x1 = int(t.outline_x_px - 2.5 * r), int(t.outline_x_px + 2.5 * r) + 1
    y0, y1 = int(t.outline_y_px - 2.5 * r), int(t.outline_y_px + 2.5 * r) + 1
    rng = np.random.default_rng(list(key))
    sub = image[y0:y1, x0:x1].astype(np.int16)
    pick = rng.random(sub.shape) < 0.05
    sign = np.where(rng.random(sub.shape) < 0.5, -1, 1)
    image[y0:y1, x0:x1] = np.clip(sub + pick * sign, 0, 255).astype(image.dtype)
    det = ClassicDetector().detect(image, fragment.classic_context(unit, "b"))
    near = [b for b in det.balls if math.hypot(b.x - t.outline_x_px, b.y - t.outline_y_px) < r]
    assert near
    ball = min(near, key=lambda b: math.hypot(b.x - t.outline_x_px, b.y - t.outline_y_px))
    error = math.hypot(ball.x - t.outline_x_px, ball.y - t.outline_y_px)
    assert ball.refined
    assert error <= LIMIT_PX
    assert error <= 2.0 * ball.centre_sigma_px


def _assert_saturated_step5_within_its_limit(ball, t) -> None:  # type: ignore[no-untyped-def]
    """The circle of step 5 of a saturated ball: within its stated limit
    (``SATURATED_STEP5_LIMIT_FRACTION`` x r), and the uncertainty covers the error."""
    from flopshot.analysis.detect import classic

    assert not ball.refined
    assert ball.saturated_fraction >= classic.SATURATED_FIT_FRACTION
    error = math.hypot(ball.x - t.outline_x_px, ball.y - t.outline_y_px)
    assert error <= classic.SATURATED_STEP5_LIMIT_FRACTION * ball.r
    assert error <= 2.0 * ball.centre_sigma_px
    assert abs(ball.r - t.outline_r_px) <= 2.0 * ball.r_sigma_px
    # The bias of a saturated ball is in the uncertainty (detector 1.7.0: 0.02 x r).
    assert ball.centre_sigma_px >= classic.EDGE_BIAS_FRACTION_SATURATED * ball.r


def test_the_circle_of_step_5_of_a_saturated_ball_is_given_with_its_limit_without_a_refinement(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Without the refinement, the circle of step 5 of this ball at rest is 2.05 px wrong (its RMS
    # passes the strict gate of 1.0 px). Review of pull request #312, finding F2: the detector of
    # commit a375f4d gave no circle (the ball was lost). Detector 1.8.0 gives the circle of step
    # 5 with the larger bias of a saturated ball in its uncertainty (1.75 px against 1.17 px).
    from flopshot.analysis.detect import classic

    monkeypatch.setattr(classic, "_refine", lambda *args, **kwargs: None)
    near, t = _rest_balls(8, 0.08, 5, "a")
    assert len(near) == 1
    _assert_saturated_step5_within_its_limit(near[0], t)


@lru_cache(maxsize=4)
def _strobe_4_shot(seed: int, albedo: float, orientation: int):
    """A shot of the stress set with the strobe 4 times (0.5 m)."""
    from flopshot.synth.study.marking import stress

    return stress.shot(0.5, seed, albedo, orientation, strobe=4.0)


@pytest.mark.parametrize(
    ("seed", "orientation"),
    [
        # Review of pull request #312, finding F2: detector 1.6.1 gave the circle of step 5 of
        # these balls at rest (1.63 px and 1.71 px wrong); the refinements (0.05 px and 0.07 px
        # from the truth) have the fit ratios 6.29 and 8.41, more than
        # ``FIT_RATIO_MAX_SATURATED``, and the detector of commit a375f4d lost the balls.
        (7, 4),
        (9, 1),
    ],
)
def test_the_saturated_ball_at_rest_that_no_refinement_fits_is_not_lost(
    seed: int, orientation: int
) -> None:
    unit, images = _strobe_4_shot(seed, 0.08, orientation)
    det = ClassicDetector().detect(images["a"], fragment.classic_context(unit, "a"))
    t = unit.truth.at_rest_images["a"]
    near = [
        b
        for b in det.balls
        if math.hypot(b.x - t.outline_x_px, b.y - t.outline_y_px) < t.outline_r_px
    ]
    assert len(near) == 1
    _assert_saturated_step5_within_its_limit(near[0], t)


@pytest.mark.parametrize(
    ("seed", "albedo", "orientation", "strobe"),
    [
        # Review of pull request #312, finding F1 (commit 2ec4d8d): a second circle beside the
        # correct circle of the ball at rest, 16.2 px and 19.9 px from the truth.
        (8, 0.08, 5, 2.5),
        (7, 0.3, 3, 2.5),
        # The strobe 4 times: the only circle of the ball at rest was 7.23 px wrong.
        (7, 0.08, 2, 4.0),
    ],
)
def test_all_the_circles_near_the_saturated_ball_at_rest_are_within_the_limit(
    seed: int, albedo: float, orientation: int, strobe: float
) -> None:
    # Each circle within 1.5 r of the ball at rest, not only the nearest one (camera B: the ball
    # at rest and its tee are one region).
    unit, images = (
        _stress_shot(seed, albedo, orientation)
        if strobe == 2.5
        else _strobe_4_shot(seed, albedo, orientation)
    )
    det = ClassicDetector().detect(images["b"], fragment.classic_context(unit, "b"))
    t = unit.truth.at_rest_images["b"]
    near = [
        b
        for b in det.balls
        if math.hypot(b.x - t.outline_x_px, b.y - t.outline_y_px) < 1.5 * t.outline_r_px
    ]
    assert len(near) == 1
    ball = near[0]
    error = math.hypot(ball.x - t.outline_x_px, ball.y - t.outline_y_px)
    assert ball.refined
    assert error <= LIMIT_PX
    assert error <= 2.0 * ball.centre_sigma_px


@pytest.mark.parametrize(
    "seed, albedo, orientation, key",
    [
        # Review of pull request #312, the perturbation test (+1 or -1 grey level on 5 % of the
        # pixels of a box of 2.5 r around the ball at rest): a second circle of the search
        # 18.3 px and 14.3 px from the ball at rest, beside the correct circle.
        (7, 0.3, 4, [33, 8, 99]),
        (8, 0.3, 4, [45, 3, 99]),
    ],
)
def test_one_circle_for_the_perturbed_saturated_ball_at_rest(
    seed: int, albedo: float, orientation: int, key: list[int]
) -> None:
    unit, images = _stress_shot(seed, albedo, orientation)
    t = unit.truth.at_rest_images["b"]
    r = t.outline_r_px
    image = images["b"].copy()
    h, w = image.shape
    x0, x1 = max(0, int(t.outline_x_px - 2.5 * r)), min(w, int(t.outline_x_px + 2.5 * r) + 1)
    y0, y1 = max(0, int(t.outline_y_px - 2.5 * r)), min(h, int(t.outline_y_px + 2.5 * r) + 1)
    rng = np.random.default_rng(key)
    box = image[y0:y1, x0:x1].astype(np.int16)
    pick = rng.random(box.shape) < 0.05
    sign = np.where(rng.random(box.shape) < 0.5, -1, 1)
    image[y0:y1, x0:x1] = np.clip(box + pick * sign, 0, 255).astype(image.dtype)
    det = ClassicDetector().detect(image, fragment.classic_context(unit, "b"))
    near = [b for b in det.balls if math.hypot(b.x - t.outline_x_px, b.y - t.outline_y_px) < r]
    assert len(near) == 1
    assert math.hypot(near[0].x - t.outline_x_px, near[0].y - t.outline_y_px) <= LIMIT_PX


@pytest.mark.parametrize(
    "seed, distance_m, marked",
    [
        # Review of pull request #312, finding F1 (renders of the reviewer): a refinement of step
        # 10 over the first two moving images, accepted only with the limit 6, 2.66 px, 3.53 px and
        # 4.39 px wrong. Detector 1.7.0 gives no circle there.
        (9052, 0.5, True),
        (9123, 0.7, False),
        (9124, 0.7, True),
    ],
)
def test_a_refinement_with_the_limit_6_that_does_not_stay_is_not_used(
    seed: int, distance_m: float, marked: bool
) -> None:
    import core_set
    from test_analysis_detect_synth import _context

    params = dict(
        profile="study-7",
        distance_m=distance_m,
        speed_mps=15.0,
        vla_deg=30.0,
        hla_deg=0.0,
        phase=0.5,
        seed=seed,
        strobe_e_per_us=2600.0,
    )
    if marked:
        params["marked"] = True
    built = core_set._build_shot(params)
    setup = core_set.shot_setup(params)
    truth = built.truth["cameras"]["b"]
    det = ClassicDetector().detect(
        built.images["b"], _context(setup.rig, setup.geometry, "b", built.truth["flashes"])
    )
    images = [truth["at_rest"]] if truth["at_rest"] is not None else []
    images += list(truth["moving"])
    for ball in det.balls:
        t = min(images, key=lambda t: math.hypot(ball.x - t["x"], ball.y - t["y"]))
        error = math.hypot(ball.x - t["x"], ball.y - t["y"])
        # Each circle is within the limit of its nearest ball image (or is a false circle far
        # from each ball image, which this test does not count).
        assert error <= LIMIT_PX or error > 0.5 * t["r"], (ball, t)


def test_the_move_of_the_run_from_the_result() -> None:
    from flopshot.analysis.detect import classic
    from flopshot.analysis.detect.shading import ShadedCircle

    def circle(x: float, y: float, r: float) -> ShadedCircle:
        return ShadedCircle(x, y, r, (0.0, 0.0, 1.0), 200.0, 10.0, 1.0, 0.1, 0.1, 5000, 5, True)

    a = circle(100.0, 100.0, 50.0)
    assert classic._saturated_move(circle(100.3, 100.4, 50.0), a) == pytest.approx(0.5)
    assert classic._saturated_move(circle(100.0, 100.0, 49.0), a) == pytest.approx(1.0)
    assert classic._saturated_move(None, a) == math.inf
    assert classic._saturated_move(circle(math.nan, 100.0, 50.0), a) == math.inf
    # The limit: 2 px at 0.5 m (r 50 px). Measured: 1.03 px or less for a refinement within 1 px
    # of the truth, 3.3 px or more for a wrong one that the rule refuses.
    assert classic.SATURATED_AGREE_FRACTION == 0.04


def test_the_limit_of_the_fit_ratio_of_a_saturated_disc() -> None:
    from flopshot.analysis.detect import classic

    assert classic._fit_ratio_max(0.69) == classic.FIT_RATIO_MAX == 3.0
    assert classic._fit_ratio_max(0.7) == classic.FIT_RATIO_MAX_SATURATED == 6.0
    # Steps 7 and 8 use the fit ratio limited to 3 for a saturated disc only.
    assert classic._sigma_ratio(4.5, 0.8) == 3.0
    assert classic._sigma_ratio(2.5, 0.8) == 2.5
    assert classic._sigma_ratio(4.5, 0.5) == 4.5
    assert math.isnan(classic._sigma_ratio(math.nan, 0.8))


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
