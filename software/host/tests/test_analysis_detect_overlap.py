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
) -> Frame:
    """One rendered frame of a slow shot: ``step_d`` ball diameters between two moving images
    (study profile, 1750 us), ``after`` flashes after the impact (None: the profile)."""
    prof = profiles.PROFILES["study"]
    rig, geometry = profiles.unit(prof, distance)
    launch = 1_000_000.0
    speed = step_d * BALL_D_M / (prof.period_us * 1e-6)
    shot = ShotSpec(ball_speed_mps=speed, vla_deg=vla, hla_deg=hla, launch_us=launch)
    pattern = profiles.pattern(prof, launch, phase * prof.period_us, after=after)
    frames = render_shot(shot, geometry, rig, pattern, seed=17, renderer=Renderer(rig))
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
    image of the chain is cut by the edge. The edge is not the outline of a ball image; the
    cut image disturbs the common radius law, and in this case the fit is refused (fit ratio
    3.4), thus the observations of step 10 stay. No observation is a wrong centre."""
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
