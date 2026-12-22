"""Tests of step 12 of the first detector: the fit of ball images that overlap
(vision-design.md section 7.3, issue #100).

- Rendered frames with a known truth (``flopshot.synth``, full size, study profile): slow shots
  whose ball images make one region. Chains of 2, 3 and 6 moving images; steps from 0.9 to 0.2
  ball diameters; the saturated ball at rest of 0.5 m; a chain cut by the edge of the image; a
  bright club head that touches the chain. The truth is the circle of the outline of each image
  (``outline_x_px``, ``outline_y_px``), as in ``test_analysis_detect_synth.py``.
- A single ball image (a fast shot): step 12 does not run.
- Rendered records of the ``ci`` size of the set ``full-wedges``: slow wedges whose ball images
  make one region for each camera get a result of two cameras.

The limit of a centre is that of a moving ball image, 0.25 px RMS (vision-design.md section
7.3). The frames are rendered once for each module (approximately 2 minutes in all).
"""

from __future__ import annotations

import functools
import math
from dataclasses import dataclass

import numpy as np
import pytest

from flopshot.analysis.calibration import ball_radius_range_px
from flopshot.analysis.detect import ClassicDetector, DetectContext, classic, find_regions
from flopshot.analysis.types import BallObservation
from flopshot.synth import Renderer, ShotSpec, render_shot
from flopshot.synth.calibration import (
    synthetic_camera_calibration,
    synthetic_session_calibration,
)
from flopshot.synth.sets import profiles

BALL_D_M = 0.04267
LIMIT_PX = 0.25


@dataclass(frozen=True, eq=False)
class Frame:
    image: np.ndarray
    context: DetectContext
    #: The truth circles (x, y, r, at rest) of the ball images, the ball at rest first.
    truth: tuple[tuple[float, float, float, bool], ...]


@functools.cache
def frame(
    step_d: float,
    cam: str = "a",
    distance: float = 0.7,
    after: int | None = None,
    vla: float = 25.0,
    hla: float = 0.0,
    phase: float = 0.5,
    seed: int = 17,
) -> Frame:
    """One rendered frame of a slow shot: ``step_d`` ball diameters between two moving images
    (study profile, 1750 us), ``after`` flashes after the impact (None: the profile)."""
    prof = profiles.PROFILES["study"]
    rig, geometry = profiles.unit(prof, distance)
    launch = 1_000_000.0
    speed = step_d * BALL_D_M / (prof.period_us * 1e-6)
    shot = ShotSpec(ball_speed_mps=speed, vla_deg=vla, hla_deg=hla, launch_us=launch)
    pattern = profiles.pattern(prof, launch, phase * prof.period_us, after=after)
    frames = render_shot(shot, geometry, rig, pattern, seed=seed, renderer=Renderer(rig))
    cams = synthetic_camera_calibration(rig)
    lo, hi = ball_radius_range_px(synthetic_session_calibration(geometry, rig), cams, cam)
    ctx = DetectContext(cam, 0, len(pattern.flashes()), lo, hi, camera_model=cams.cameras[cam])
    t = frames.truth
    truth = [(t.at_rest_images[cam], True)] + [(f.images[cam], False) for f in t.moving()]
    circles = tuple(
        (p.outline_x_px, p.outline_y_px, p.outline_r_px, rest) for p, rest in truth if p.visible
    )
    return Frame(frames.images[cam], ctx, circles)


@functools.cache
def detected(f: Frame) -> tuple[BallObservation, ...]:
    return ClassicDetector().detect(f.image, f.context).balls


def inside(f: Frame) -> list[tuple[float, float, float, bool]]:
    h, w = f.image.shape
    return [t for t in f.truth if t[2] < t[0] < w - t[2] and t[2] < t[1] < h - t[2]]


def step_of(f: Frame, t: tuple[float, float, float, bool]) -> float:
    """The distance of a truth image to the nearest other one, in ball diameters."""
    return min(math.hypot(t[0] - o[0], t[1] - o[1]) / (2.0 * t[2]) for o in f.truth if o is not t)


def match(f: Frame) -> list[tuple[tuple[float, float, float, bool], BallObservation]]:
    """Each observation with its nearest truth image (each observation once)."""
    out = []
    for b in detected(f):
        t = min(f.truth, key=lambda t: math.hypot(t[0] - b.x, t[1] - b.y))
        out.append((t, b))
    return out


def error(t, b) -> float:
    return math.hypot(b.x - t[0], b.y - t[1])


def assert_no_wrong_centre(f: Frame) -> None:
    """Each observation is one ball image: within 3 x its uncertainty of the nearest truth
    image (not a centre between two images)."""
    for t, b in match(f):
        assert error(t, b) < max(3.0 * b.centre_sigma_px, LIMIT_PX), (t, b)


def assert_found_in_the_limit(f: Frame, images) -> None:
    errs = []
    for t in images:
        near = [b for b in detected(f) if math.hypot(b.x - t[0], b.y - t[1]) < 0.25 * t[2]]
        assert near, f"no observation for the image {t}"
        errs.append(min(error(t, b) for b in near))
    assert math.sqrt(np.mean(np.square(errs))) < LIMIT_PX, errs


# ---------------------------------------------------------------- the fit of a chain


@pytest.mark.parametrize("after", [2, 3, 6])
def test_each_image_of_a_chain_gets_its_centre_inside_the_limit(after: int) -> None:
    # The first moving image 0.63 ball diameters after the ball at rest: all the images make
    # one region.
    f = frame(0.7, after=after, phase=0.9)
    moving = [t for t in inside(f) if not t[3]]
    assert len(moving) == after
    assert_found_in_the_limit(f, moving)
    assert_no_wrong_centre(f)
    assert all(b.merged and b.refined for b in detected(f))


@pytest.mark.parametrize(("step_d", "cam"), [(0.9, "a"), (0.6, "b"), (0.45, "a")])
def test_the_centres_are_inside_the_limit_down_to_the_smallest_step(
    step_d: float, cam: str
) -> None:
    f = frame(step_d, cam=cam)
    images = [t for t in inside(f) if step_of(f, t) >= classic.OVERLAP_STEP_MIN_D]
    assert len(images) >= 4
    assert_found_in_the_limit(f, images)
    assert_no_wrong_centre(f)


@pytest.mark.parametrize("step_d", [0.3, 0.2])
def test_images_below_the_smallest_step_give_no_wrong_centre_of_step_12(step_d: float) -> None:
    """Below ``OVERLAP_STEP_MIN_D`` step 12 gives no observation for an image whose neighbour
    has nearly the same brightness (not one centre for two images), or it refuses the region.
    (If it refuses, the observations of step 10 stay: see vision-design.md section 7.3, "Cases
    that fail".)"""
    assert step_d < classic.OVERLAP_STEP_MIN_D
    f = frame(step_d)
    search = find_regions(f.image, f.context)
    for region in search.regions:
        got = classic.balls_in_chain(f.image, region, f.context, search)
        for b in got or ():
            t = min(f.truth, key=lambda t: math.hypot(t[0] - b.x, t[1] - b.y))
            assert t[3] or step_of(f, t) >= classic.OVERLAP_STEP_MIN_D, (t, b)
            assert error(t, b) < max(3.0 * b.centre_sigma_px, LIMIT_PX), (t, b)


def test_the_saturated_ball_at_rest_and_the_chain_at_0_5_m() -> None:
    f = frame(0.7, cam="a", distance=0.5)
    rest = f.truth[0]
    # The first moving image is 0.36 ball diameters from the ball at rest: below the smallest
    # step, it gives no observation; the ball at rest keeps its observation.
    near = [b for b in detected(f) if math.hypot(b.x - rest[0], b.y - rest[1]) < 0.25 * rest[2]]
    assert near and near[0].saturated_fraction > 0.0
    first = f.truth[1]
    assert step_of(f, first) < classic.OVERLAP_STEP_MIN_D
    assert not [
        b for b in detected(f) if math.hypot(b.x - first[0], b.y - first[1]) < 0.25 * first[2]
    ]
    assert_found_in_the_limit(
        f, [t for t in inside(f) if step_of(f, t) >= classic.OVERLAP_STEP_MIN_D]
    )
    assert_no_wrong_centre(f)


def test_0_50m_chain_with_saturated_ball_at_rest_converges_in_camera_b() -> None:
    # Regression test for PR #281 F1: reducing coarse ITERATIONS to 15 truncated convergence on
    # 0.50 m camera B chains with a saturated ball at rest (1.119 px error, 3.15 x sigma).
    f = frame(0.9, cam="b", distance=0.5, vla=35.0, hla=-5.0, phase=0.5, seed=27)
    rest = f.truth[0]
    assert rest[3]
    near = [b for b in detected(f) if math.hypot(b.x - rest[0], b.y - rest[1]) < 0.25 * rest[2]]
    assert near
    rest_obs = min(near, key=lambda b: error(rest, b))
    rest_err = error(rest, rest_obs)
    assert rest_err < 0.5
    assert rest_err / rest_obs.centre_sigma_px < 3.0
    assert_found_in_the_limit(
        f, [t for t in inside(f) if step_of(f, t) >= classic.OVERLAP_STEP_MIN_D]
    )
    assert_no_wrong_centre(f)


def test_noise_of_the_rendered_frame_is_in_the_uncertainty() -> None:
    """The reported uncertainty of a centre is not smaller than its error (all the frames of
    this module with a step of 0.45 or more)."""
    z = []
    for f in (frame(0.9), frame(0.6, cam="b"), frame(0.45), frame(0.7, after=6, phase=0.9)):
        for t, b in match(f):
            if step_of(f, t) >= classic.OVERLAP_STEP_MIN_D:
                z += [(b.x - t[0]) / b.centre_sigma_px, (b.y - t[1]) / b.centre_sigma_px]
    assert len(z) >= 30
    assert math.sqrt(np.mean(np.square(z))) < 1.5


def test_a_chain_cut_by_the_edge_of_the_image_gives_no_wrong_centre() -> None:
    """The right part of the frame is cut away (the coordinates of the pixels stay): the last
    image of the chain is cut by the edge. The cut image disturbs the common radius law (its
    neighbour was 3.2 px wrong), thus step 12 refuses a fit with a disc cut by the edge and the
    observations of step 10 stay. No observation is a wrong centre."""
    f = frame(0.9, distance=0.5, vla=45.0, phase=0.9)
    x_cut = int(f.truth[-1][0]) + 10
    g = Frame(np.ascontiguousarray(f.image[:, :x_cut]), f.context, f.truth)
    assert len(inside(g)) == len(f.truth) - 1
    assert detected(g)
    assert_no_wrong_centre(g)


def test_a_club_head_that_touches_the_chain_gives_no_wrong_centre() -> None:
    f = frame(0.7)
    img = f.image.copy()
    x, y, r, _ = f.truth[0]
    # A bright head behind the ball at rest that touches it (the club in the frame).
    img[int(y - 1.2 * r) : int(y + 0.6 * r), int(x + 0.9 * r) : int(x + 2.6 * r)] = 190
    g = Frame(img, f.context, f.truth)
    assert_no_wrong_centre(g)


# ---------------------------------------------------------------- one image: no change


def test_step_12_changes_nothing_for_ball_images_that_do_not_overlap(monkeypatch) -> None:
    # Fast: 1.4 ball diameters between the images, the first one 1.3 after the ball at rest.
    f = frame(1.4, phase=0.95)
    before = detected(f)
    results = []
    original = classic.balls_in_chain

    def spy(*args, **kwargs):
        got = original(*args, **kwargs)
        results.append(got)
        return got

    monkeypatch.setattr(classic, "balls_in_chain", spy)
    again = ClassicDetector().detect(f.image, f.context).balls
    # Step 12 runs only on the large region of the mat (a piece of step 3a), and refuses it.
    assert results == [None] * len(results)
    assert again == before
    assert len(before) == len(inside(f))
    assert not any(b.merged for b in before)


# ---------------------------------------------------------------- the rules at their limits


def ball(x: float, amplitude: float = 100.0, y: float = 300.0, r: float = 40.0):
    from flopshot.analysis.detect.overlap import OverlapBall

    return OverlapBall(
        x=x,
        y=y,
        r=r,
        centre_sigma_px=0.1,
        r_sigma_px=0.1,
        amplitude=amplitude,
        overlap=0.3,
        step_d=0.4,
        robust_dn=1.0,
        free_arc_deg=200.0,
    )


@pytest.mark.parametrize(("step_d", "dropped"), [(0.39, {0, 1}), (0.41, set())])
def test_the_smallest_step_at_its_limit(step_d: float, dropped: set[int]) -> None:
    # Two images of the same brightness: below the smallest step neither gives an observation.
    assert classic.OVERLAP_STEP_MIN_D == 0.4
    balls = (ball(500.0), ball(500.0 + step_d * 80.0))
    assert classic._below_smallest_step(balls) == dropped


@pytest.mark.parametrize(("ratio", "dropped"), [(1.49, {0, 1}), (1.51, {1})])
def test_the_brightness_ratio_of_the_ball_at_rest_at_its_limit(
    ratio: float, dropped: set[int]
) -> None:
    # Below the smallest step: the brighter image (the ball at rest) keeps its observation only
    # if it is OVERLAP_REST_RATIO (1.5) times or more brighter.
    assert classic.OVERLAP_REST_RATIO == 1.5
    balls = (ball(500.0, amplitude=100.0 * ratio), ball(500.0 + 0.3 * 80.0))
    assert classic._below_smallest_step(balls) == dropped


@pytest.mark.parametrize(
    ("x", "y", "cut"),
    [
        (40.0, 300.0, False),
        (39.0, 300.0, True),
        (1239.0, 300.0, False),
        (1240.0, 300.0, True),
        (500.0, 40.0, False),
        (500.0, 39.0, True),
        (500.0, 759.0, False),
        (500.0, 760.0, True),
    ],
)
def test_a_disc_cut_by_one_pixel_is_refused(x: float, y: float, cut: bool) -> None:
    # A frame of 1280 x 800 px, r = 40 px: the disc touches the first or the last pixel, or it
    # is cut by 1 px.
    balls = (ball(x, y=y), ball(640.0, y=400.0))
    assert classic._cut_by_the_edge(balls, (800, 1280)) is cut


def chain_of(f: Frame):
    """The search and the region of the chain of ``f`` that step 12 accepts."""
    search = find_regions(f.image, f.context)
    for region in search.regions:
        if classic.balls_in_chain(f.image, region, f.context, search):
            return search, region
    raise AssertionError("no chain")


def test_the_gate_of_the_fit_ratio_at_its_value(monkeypatch) -> None:
    from dataclasses import replace

    from flopshot.analysis.detect import overlap

    f = frame(0.9)
    search, region = chain_of(f)
    original = overlap.fit_overlap
    value = [0.0]

    def with_ratio(*args, **kwargs):
        fit = original(*args, **kwargs)
        # The noise 1 grey level: the fit ratio of the region is exactly ``value``; the own
        # ratio of each image does not change.
        balls = tuple(replace(b, robust_dn=b.robust_dn / fit.noise_dn) for b in fit.balls)
        return replace(fit, balls=balls, noise_dn=1.0, robust_dn=value[0])

    monkeypatch.setattr(overlap, "fit_overlap", with_ratio)
    assert classic.OVERLAP_FIT_RATIO_MAX == 3.5
    value[0] = 3.5
    assert classic.balls_in_chain(f.image, region, f.context, search)
    value[0] = math.nextafter(3.5, 4.0)
    assert classic.balls_in_chain(f.image, region, f.context, search) is None
    value[0] = math.nan
    assert classic.balls_in_chain(f.image, region, f.context, search) is None


def test_the_gate_of_the_area_of_disagreement_at_its_value(monkeypatch) -> None:
    from flopshot.analysis.detect import overlap

    f = frame(0.9)
    search, region = chain_of(f)
    original = overlap._outline_start
    value = [0.0]

    def with_mismatch(*args, **kwargs):
        circles, axis, _ = original(*args, **kwargs)
        return circles, axis, value[0]

    monkeypatch.setattr(overlap, "_outline_start", with_mismatch)
    assert classic.OVERLAP_MISMATCH_MAX == 0.7
    value[0] = 0.7
    assert classic.balls_in_chain(f.image, region, f.context, search)
    value[0] = math.nextafter(0.7, 1.0)
    assert classic.balls_in_chain(f.image, region, f.context, search) is None


# ---------------------------------------------------------------- saturated objects


def bar(
    f: Frame, length: float, width: float, angle: float, centre=None, seed: int = 1
) -> np.ndarray:
    """``f.image`` with a saturated bar (255, the edge blurred, noise of 2 grey levels in it):
    ``length`` x ``width`` ball radii, at ``angle`` (radians), on the mat (review of pull
    request #236, F2)."""
    import cv2

    base = f.image.astype(np.float64)
    h, w = base.shape
    r = f.truth[0][2]
    cx, cy = (w / 2.0, 0.78 * h) if centre is None else centre
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float64)
    c, s = math.cos(angle), math.sin(angle)
    u = (xx - cx) * c + (yy - cy) * s
    v = -(xx - cx) * s + (yy - cy) * c
    inside = ((np.abs(u) <= length * r / 2) & (np.abs(v) <= width * r / 2)).astype(np.float64)
    m = cv2.GaussianBlur(inside, (0, 0), 0.8) * 255.0
    noise = np.random.default_rng(seed).normal(0.0, 2.0, base.shape) * (m > 5)
    return np.clip(np.round(np.maximum(base, m) + noise), 0, 255).astype(np.uint8)


def chain_results(monkeypatch, image: np.ndarray, context: DetectContext) -> list:
    """The results of step 12 (``balls_in_chain``) for each region of one detection."""
    results = []
    original = classic.balls_in_chain

    def spy(*args, **kwargs):
        got = original(*args, **kwargs)
        results.append(got)
        return got

    monkeypatch.setattr(classic, "balls_in_chain", spy)
    ClassicDetector().detect(image, context)
    return results


# The bars that gave a chain of false observations of step 12 (detector 1.5.0 before the
# shading test): length and width in ball radii, angle in radians.
FALSE_CHAIN_BARS = [
    (4.0, 1.6, 0.3),
    (5.0, 1.6, 1.0),
    (5.0, 2.0, 0.3),
    (6.0, 1.6, 1.0),
    (6.0, 2.0, 0.3),
    (6.0, 2.0, 1.0),
]


@pytest.mark.parametrize(("length", "width", "angle"), FALSE_CHAIN_BARS)
def test_a_saturated_bar_gives_no_observation_of_step_12(
    monkeypatch, length: float, width: float, angle: float
) -> None:
    # A fast shot (step 12 finds no chain), with a saturated bar on the mat. Its saturated
    # pixels fit a chain of spheres of any brightness; the shading test refuses it.
    f = frame(1.4, phase=0.95)
    img = bar(f, length, width, angle)
    assert all(got is None for got in chain_results(monkeypatch, img, f.context))


def test_a_frame_with_twelve_saturated_bars_gives_no_observation_of_step_12(monkeypatch) -> None:
    f = frame(1.4, phase=0.95)
    img = f.image
    for k, (cx, cy) in enumerate(
        (x, y) for y in (120.0, 330.0, 560.0) for x in (450.0, 650.0, 850.0, 1050.0)
    ):
        g = Frame(img, f.context, f.truth)
        img = bar(g, 6.0, 1.6, 1.0, centre=(cx, cy), seed=3 + k)
    from flopshot.analysis.detect import overlap

    stage_2 = []
    original = overlap._shading_fit

    def count(*args, **kwargs):
        stage_2.append(1)
        return original(*args, **kwargs)

    monkeypatch.setattr(overlap, "_shading_fit", count)
    results = chain_results(monkeypatch, img, f.context)
    assert all(got is None for got in results)
    # The tests before stage 2 refuse the bars: the frame does not pay for 12 joint fits.
    assert len(stage_2) <= 1


def test_the_places_of_the_start_circles() -> None:
    from flopshot.analysis.detect import overlap

    # Two circles on one saturated image are one place; the circles along a bar are many
    # places, also when each one is nearer than a radius to the next one.
    assert overlap._places([(100.0, 50.0, 20.0), (108.0, 50.0, 20.0)], [0, 1]) == 1
    along = [(100.0 + 15.0 * k, 50.0, 20.0) for k in range(7)]
    assert overlap._places(along, list(range(7))) == 4
    assert overlap._places(along, []) == 0


# ---------------------------------------------------------------- ci size, slow wedges


def test_slow_wedges_of_the_ci_size_get_two_cameras(tmp_path_factory) -> None:
    from flopshot.analysis import analyse_record, record_input
    from flopshot.storage.reader import read_session, read_shot
    from flopshot.synth.calibration import SyntheticCalibrationProvider
    from flopshot.synth.sets.build import jobs, write_job

    out = tmp_path_factory.mktemp("ci-wedges")
    (job,) = jobs(sets=["full-wedges"], profiles=["study"], distances=[0.7], size="ci", count=12)
    data = read_session(write_job(job, out).folder)
    # Records 8 and 12: 19.0 m/s and 17.6 m/s, 0.76 and 0.70 ball diameters between the
    # images. Detector 1.4.0 gave no ball image after the impact in either camera.
    for ref in data.records:
        if ref.number not in (8, 12):
            continue
        rec = read_shot(ref.path, load_images=True)
        res = analyse_record(record_input(data, ref.path, rec, SyntheticCalibrationProvider()))
        assert set(res.cameras_used) == {"a", "b"}, ref.number
        for cam in "ab":
            assert len(res.association.moving.get(cam, ())) >= 5, (ref.number, cam)


def test_step_12_first_skips_step_10_refinement_and_falls_back(monkeypatch) -> None:
    from flopshot.analysis.detect import overlap, shading

    f = frame(0.9)
    search, region = chain_of(f)
    refine_calls = [0]
    orig_refine = shading.refine_circle

    def count_refine(*args, **kwargs):
        refine_calls[0] += 1
        return orig_refine(*args, **kwargs)

    monkeypatch.setattr(shading, "refine_circle", count_refine)
    out = classic.balls_in_region(f.image, region, f.context, search)
    assert len(out) >= 2
    assert refine_calls[0] == 0

    # When step 12 gives no result on a skipped region, step 10 refinement still runs cleanly.
    monkeypatch.setattr(overlap, "fit_overlap", lambda *args, **kwargs: None)
    refine_calls[0] = 0
    classic.balls_in_region(f.image, region, f.context, search)
    assert refine_calls[0] > 0


def test_disc_union_and_sparse_union_fit_match_exact_geometry() -> None:
    from flopshot.analysis.detect import overlap

    circles = [(115.3, 82.7, 24.5), (141.8, 101.2, 24.2), (170.0, 122.0, 23.9)]
    x0, y0, w, h = 80, 45, 130, 120
    got = overlap._disc_union((h, w), x0, y0, circles)
    yy, xx = np.mgrid[y0 : y0 + h, x0 : x0 + w]
    expected = np.zeros((h, w), dtype=bool)
    for cx, cy, r in circles:
        expected |= (xx - cx) ** 2 + (yy - cy) ** 2 <= r * r
    np.testing.assert_array_equal(got, expected)

    # Sparse _union_fit fits the outline points of shifted circles cleanly.
    axis = overlap._Axis(142.0, 102.0, 0.8, 0.6, 24.0)
    angles = np.linspace(0.0, 2.0 * math.pi, 360, endpoint=False)
    pts_all = []
    for cx, cy, r in circles:
        px = cx + r * np.cos(angles)
        py = cy + r * np.sin(angles)
        # Keep only outer boundary points outside the other circles.
        out_mask = np.ones_like(px, dtype=bool)
        for ox, oy, orr in circles:
            if (ox, oy) != (cx, cy):
                out_mask &= (px - ox) ** 2 + (py - oy) ** 2 > (orr - 0.1) ** 2
        pts_all.append(np.column_stack([px[out_mask], py[out_mask]]))
    pts = np.vstack(pts_all)
    init = np.array([[c[0] + 1.5, c[1] - 1.2] for c in circles])
    c_fit, a_fit, _, rob = overlap._union_fit(pts, init, 25.0, 0.0, axis)
    assert rob < 0.25
    assert abs(a_fit - 24.2) < 0.5
    np.testing.assert_allclose(c_fit, np.array([[c[0], c[1]] for c in circles]), atol=0.6)


def test_fit_overlap_final_prune_pass_keeps_start_and_balls_aligned(monkeypatch) -> None:
    from flopshot.analysis.detect import overlap

    start = [(200.0 + 40.0 * k, 200.0, 25.0) for k in range(5)]
    img = np.zeros((400, 500), dtype=np.uint8)
    mask = np.zeros((400, 500), dtype=bool)
    mask[160:240, 160:400] = True
    prune_calls = 0

    def fake_prune(*args, **kwargs):
        nonlocal prune_calls
        prune_calls += 1
        return np.zeros(1)

    def fake_shading_fit(
        _img,
        _use,
        _bg,
        _lens,
        spheres,
        _axis,
        _phases,
        _p_start=None,
        *,
        early_prune=False,
        final=True,
    ):
        n = len(spheres)
        balls = tuple(ball(s[0], y=s[1], r=s[2]) for s in spheres)
        fit = overlap.OverlapFit(
            balls=balls,
            start=(),
            outline_mismatch=0.0,
            rms_dn=1.0,
            robust_dn=1.0,
            noise_dn=1.0,
            iterations=1,
            converged=True,
            pixels=100,
            spheres=tuple(spheres),
        )
        # Keep dropping the last sphere on every coarse pass, even on the final pass.
        keep = [True] * (n - 1) + [False] if not final else [True] * n
        return fit, keep, np.zeros(3 * n + 8)

    monkeypatch.setattr(overlap, "_prune_params", fake_prune)
    monkeypatch.setattr(overlap, "_shading_fit", fake_shading_fit)
    got = overlap.fit_overlap(img, mask, r_min=20.0, r_max=30.0, n_max=5, start=start)
    assert got is not None
    assert prune_calls == overlap.PRUNE_PASSES
    assert len(got.start) == len(got.balls) == 5 - overlap.PRUNE_PASSES


def test_early_collapsed_uses_distorted_outline_and_handles_none(monkeypatch) -> None:
    from flopshot.analysis.calibration import CameraModel
    from flopshot.analysis.detect import overlap, shading

    model = CameraModel(
        fx_px=1420.0,
        fy_px=1415.0,
        cx_px=645.0,
        cy_px=395.0,
        dist=(-0.25, 0.08, 0.0, 0.0, 0.0),
        width_px=1280,
        height_px=800,
    )
    lens = shading.Lens.of(model, (800, 1280))
    # Spheres far apart: fast pre-check returns False without calling outline_circle.
    monkeypatch.setattr(
        shading,
        "outline_circle",
        lambda *_a, **_kw: (_ for _ in ()).throw(AssertionError("unexpected outline_circle call")),
    )
    assert not overlap._early_collapsed(
        lens,
        np.array([[400.0, 400.0], [500.0, 400.0]]),
        np.array([40.0, 40.0]),
    )

    # Pre-check triggers, but outline distance >= 0.95 * PRUNE_STEP_D * (or0 + or1): returns False.
    monkeypatch.undo()
    c_mid = np.array([[100.0, 100.0], [109.5, 100.0]])
    r_mid = np.array([40.0, 40.0])
    out0 = shading.outline_circle(lens, np.array([100.0, 100.0, 40.0, 0.0, 0.0, 0.0]))
    out1 = shading.outline_circle(lens, np.array([109.5, 100.0, 40.0, 0.0, 0.0, 0.0]))
    assert out0 is not None and out1 is not None
    assert math.hypot(out0[0] - out1[0], out0[1] - out1[1]) > (
        0.95 * overlap.PRUNE_STEP_D * (out0[2] + out1[2])
    )
    assert not overlap._early_collapsed(lens, c_mid, r_mid)

    # Under barrel distortion, sphere separation 8.5 px (> 0.095 * 80) is still collapsed in
    # distorted outline space (< 0.95 * PRUNE_STEP_D * (or0 + or1)): returns True.
    c_close = np.array([[100.0, 100.0], [108.5, 100.0]])
    assert overlap._early_collapsed(lens, c_close, r_mid)

    # Degenerate outline_circle returning None does not crash.
    monkeypatch.setattr(shading, "outline_circle", lambda *_a, **_kw: None)
    assert not overlap._early_collapsed(lens, c_close, r_mid)


# ---------------------------------------------------------------- the early stop of stage 1 (#370)

R_MIN, R_MAX = 30.0, 53.0


def area_of(shape: str) -> np.ndarray:
    """An area (bool) with the outline of an object that is not a chain, or of a chain. The
    radius of a ball image is 40 px; the permitted range is ``R_MIN`` to ``R_MAX``."""
    yy, xx = np.mgrid[0:420, 0:640].astype(np.float64)
    if shape == "bar":  # narrower than a ball image
        return (np.abs(xx - 320) <= 200) & (np.abs(yy - 200) <= 18)
    if shape == "tee with a wide cup":  # the cup passes the limit of the width
        stem = (np.abs(xx - 320) <= 6) & (yy > 20) & (yy < 400)
        return stem | ((np.abs(xx - 320) <= 27) & (yy > 20) & (yy < 65))
    if shape == "tee":  # a cup on a stem
        stem = (np.abs(xx - 320) <= 9) & (yy >= 100) & (yy <= 330)
        return stem | ((np.abs(xx - 320) <= 26) & (yy >= 90) & (yy <= 112))
    if shape == "club":  # the face of a head, higher at the toe, with a piece of the shaft
        face = (xx >= 220) & (xx <= 430) & (np.abs(yy - 280) <= 12 + 0.05 * (xx - 220))
        return face | ((np.abs(xx - 225) <= 8) & (yy >= 262) & (yy <= 292))
    n = int(shape.removeprefix("chain "))
    out = np.zeros(yy.shape, dtype=bool)
    for k in range(n):
        out |= (xx - 60 - 62 * k) ** 2 + (yy - 180 - 3 * k) ** 2 <= (40 - k) ** 2
    return out


def two_discs_with_a_tee() -> np.ndarray:
    """An area (bool) of 2 ball images (radius 53 px, 0.46 ball diameters apart) and a tee below
    the first one. The candidate of 4 discs has a spare disc with a very large radius (the areas
    of this type are from the review of pull request #393)."""
    yy, xx = np.mgrid[0:300, 0:260].astype(np.float64)
    out = (xx - 160) ** 2 + (yy - 100) ** 2 <= 53**2
    out |= (xx - 113) ** 2 + (yy - 111) ** 2 <= 53**2
    out |= (np.abs(xx - 160) <= 7) & (yy > 100) & (yy < 215)
    return out | ((np.abs(xx - 160) <= 15) & (yy > 149) & (yy < 170))


def stage_1(
    monkeypatch,
    area: np.ndarray,
    margin: float | None,
    mismatch_max: float = classic.OVERLAP_MISMATCH_MAX,
    r_min: float = R_MIN,
    r_max: float = R_MAX,
):
    """The result of stage 1 and the number of its fits."""
    from flopshot.analysis.detect import overlap

    fits = []
    original = overlap._union_fit

    def count(*args):
        fits.append(1)
        return original(*args)

    with monkeypatch.context() as m:
        m.setattr(overlap, "_union_fit", count)
        got = overlap._outline_start(area, 0, 0, r_min, r_max, 8, area.shape, margin, mismatch_max)
    return got, len(fits)


@pytest.mark.parametrize(
    ("shape", "most_fits"), [("bar", 0), ("tee", 0), ("club", 0), ("tee with a wide cup", 4)]
)
def test_stage_1_stops_early_on_an_area_that_is_not_a_chain(
    monkeypatch, shape: str, most_fits: int
) -> None:
    area = area_of(shape)
    margin = classic.OVERLAP_START_RADIUS_MARGIN
    got, fits = stage_1(monkeypatch, area, margin)
    assert got is None
    assert fits <= most_fits
    # Without the early stop: more fits, and the gates after stage 1 refuse the area.
    old, old_fits = stage_1(monkeypatch, area, None)
    assert old_fits > fits
    assert old is not None
    in_range = all(R_MIN * (1 - margin) <= c[2] <= R_MAX * (1 + margin) for c in old[0])
    assert old[2] > classic.OVERLAP_MISMATCH_MAX or not in_range


@pytest.mark.parametrize("n", [1, 2, 3, 5, 8])
def test_stage_1_of_a_chain_does_not_change_with_the_early_stop(monkeypatch, n: int) -> None:
    area = area_of(f"chain {n}")
    got, fits = stage_1(monkeypatch, area, classic.OVERLAP_START_RADIUS_MARGIN)
    old, old_fits = stage_1(monkeypatch, area, None)
    assert got is not None and len(got[0]) == n
    assert got == old
    assert fits == old_fits


def test_a_very_large_disc_does_not_stop_two_ball_images_with_a_tee(monkeypatch) -> None:
    from flopshot.analysis.detect import overlap

    area, margin = two_discs_with_a_tee(), classic.OVERLAP_START_RADIUS_MARGIN
    gates = (43.0, 74.0, classic.OVERLAP_MISMATCH_MAX, margin)
    old, old_fits = stage_1(monkeypatch, area, None, r_min=43.0, r_max=74.0)
    assert old is not None and len(old[0]) == 2
    assert overlap._start_passes(old[0], old[2], *gates)
    # The candidate of 2 discs passes the gates: the start of the code without the early stop.
    got, fits = stage_1(monkeypatch, area, margin, r_min=43.0, r_max=74.0)
    assert got == old
    assert fits == old_fits >= overlap.RUNAWAY_FROM
    # The candidate of 4 discs has a very large disc: if no candidate passes, stage 1 stops there.
    got, fits = stage_1(monkeypatch, area, margin, mismatch_max=0.0, r_min=43.0, r_max=74.0)
    assert got is None
    assert fits == overlap.RUNAWAY_FROM


@pytest.mark.parametrize(
    ("radii", "mismatch", "margin", "passes"),
    [
        ((24.0, 63.59), 0.7, 0.2, True),  # at the limits
        ((23.9, 40.0), 0.1, 0.2, False),
        ((40.0, 63.7), 0.1, 0.2, False),
        ((40.0, 40.0), 0.71, 0.2, False),
        ((40.0, 40.0), math.nan, 0.2, True),  # given start circles: no area of disagreement
        ((10.0, 900.0), 0.1, None, True),  # no test of the radii
    ],
)
def test_the_gates_of_the_start(radii, mismatch: float, margin, passes: bool) -> None:
    from flopshot.analysis.detect import overlap

    circles = [(0.0, 0.0, r) for r in radii]
    assert overlap._start_passes(circles, mismatch, 30.0, 53.0, 0.7, margin) is passes


def test_the_width_limit_of_the_early_stop_at_its_value(monkeypatch) -> None:
    # One disc smaller than R_MIN x (1 - margin) stops before the first fit, a larger one not.
    margin = classic.OVERLAP_START_RADIUS_MARGIN
    yy, xx = np.mgrid[0:120, 0:120]
    for r, stops in ((R_MIN * (1 - margin) - 1.0, True), (R_MIN * (1 - margin) + 1.0, False)):
        area = (xx - 60) ** 2 + (yy - 60) ** 2 <= r * r
        got, fits = stage_1(monkeypatch, area, margin)
        assert (got is None, fits == 0) == (stops, stops)


@pytest.mark.parametrize("step_d", [0.5, 0.9])
def test_the_early_stop_does_not_change_the_result_of_a_rendered_chain(
    monkeypatch, step_d: float
) -> None:
    from flopshot.analysis.detect import overlap

    f = frame(step_d)
    search, region = chain_of(f)
    new = classic.balls_in_chain(f.image, region, f.context, search)
    original = overlap._outline_start
    monkeypatch.setattr(overlap, "_outline_start", lambda *a: original(*a[:7]))
    assert new is not None
    assert new == classic.balls_in_chain(f.image, region, f.context, search)


# ---------------------------------------------------------------- step 12 before step 10 (#370)


def fit_at(x: float, y: float, r: float):
    from flopshot.analysis.detect.circlefit import CircleFit

    return CircleFit(x, y, r, np.zeros(64), np.ones(64, dtype=bool), 0.1, 64, 360.0, 0.1, 0.1)


def test_step_12_runs_first_only_if_the_circles_do_not_explain_the_region() -> None:
    f = frame(0.9)
    search, region = chain_of(f)
    circles = [(fit_at(x, y, r), None) for x, y, r, _ in f.truth]

    def first(found) -> bool:
        return classic._step_12_first(f.image, region, f.context, search, None, found)

    assert first([])  # no circle at all
    assert first(circles[:2])  # two images of the chain
    assert not first(circles)  # each image has its circle: step 10 explains the region
    _, y, r, _ = f.truth[0]
    # A circle that the edge of the frame cuts: step 12 refuses a cut disc, step 10 comes first.
    assert not first([*circles[:2], (fit_at(5.0, y, r), None)])


def test_the_limit_of_step_12_first_at_its_value(monkeypatch) -> None:
    f = frame(0.9)
    search, region = chain_of(f)
    x, y, r, _ = f.truth[0]
    limit = classic.STEP_12_FIRST_OUTSIDE * math.pi * r * r
    assert classic.STEP_12_FIRST_OUTSIDE > classic.MERGED_OUTSIDE_MAX
    for pixels, first in ((math.floor(limit), False), (math.floor(limit) + 1, True)):
        monkeypatch.setattr(classic, "_outside_pixels", lambda *a, n=pixels: (0.0, 0.0, n))
        found = [(fit_at(x, y, r), None)]
        assert classic._step_12_first(f.image, region, f.context, search, None, found) is first
