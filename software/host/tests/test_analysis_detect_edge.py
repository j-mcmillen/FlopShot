"""Tests of detector 1.6.0 (vision-design.md section 7.3, issue #241).

- A ball image that the edge of the frame cuts (step 6a): the cut part of a circle; the centre
  of a cut image up to the limit ``CUT_PART_MAX``; no observation above it; the limit at its
  two sides; the second run of the refinement and its agreement; the part of the uncertainty.
  The gate of the shift stays for a circle that the frame does not cut. Objects at the edge
  that are not ball images.
- Step 10, two circles that are the same ball image (``MERGED_OWN_PART_MIN``): the part of a
  circle outside another one; the rule at its limit; which circle stays; the ball at rest and
  the first moving image at overlaps where the two are separate images.

Rendered frames with a known truth (``flopshot.synth``, full size), as in
``test_analysis_detect_overlap.py``. The truth is the circle of the outline of each image.
"""

from __future__ import annotations

import functools
import math
from dataclasses import dataclass, replace

import numpy as np
import pytest

from flopshot.analysis.calibration import ball_radius_range_px
from flopshot.analysis.detect import ClassicDetector, DetectContext, classic, shading
from flopshot.analysis.types import BallObservation
from flopshot.synth import Renderer, ShotSpec, render_shot
from flopshot.synth.calibration import (
    synthetic_camera_calibration,
    synthetic_session_calibration,
)
from flopshot.synth.sets import profiles
from flopshot.synth.shot import shot_truth

SHAPE = (800, 1280)
LAUNCH_US = 1_000_000.0


@dataclass(frozen=True, eq=False)
class Frame:
    image: np.ndarray
    context: DetectContext
    #: The truth circles (x, y, r) of the ball at rest and of each moving image.
    rest: tuple[float, float, float]
    moving: tuple[tuple[float, float, float], ...]


def _spec(speed: float, vla: float, tee_x: float = 0.0) -> ShotSpec:
    return ShotSpec(
        ball_speed_mps=speed,
        vla_deg=vla,
        hla_deg=0.0,
        launch_us=LAUNCH_US,
        ball_fixture_m=(tee_x, 0.0, 0.030),
    )


def _circles(truth, cam: str):
    rest = truth.at_rest_images[cam]
    moving = tuple(
        (p.outline_x_px, p.outline_y_px, p.outline_r_px)
        for p in (f.images[cam] for f in truth.moving())
    )
    return (rest.outline_x_px, rest.outline_y_px, rest.outline_r_px), moving


@functools.cache
def frame(
    first_us: float,
    cam: str = "b",
    distance: float = 0.5,
    speed: float = 55.0,
    vla: float = 12.0,
    profile: str = "study",
    tee_x: float = 0.0,
) -> Frame:
    """One rendered frame of a shot; ``first_us``: the time of the first flash after the
    launch."""
    prof = profiles.PROFILES[profile]
    rig, geometry = profiles.unit(prof, distance)
    shot = _spec(speed, vla, tee_x)
    pattern = profiles.pattern(prof, LAUNCH_US, first_us)
    frames = render_shot(shot, geometry, rig, pattern, seed=241, renderer=Renderer(rig))
    cams = synthetic_camera_calibration(rig)
    lo, hi = ball_radius_range_px(synthetic_session_calibration(geometry, rig), cams, cam)
    ctx = DetectContext(cam, 0, len(pattern.flashes()), lo, hi, camera_model=cams.cameras[cam])
    rest, moving = _circles(frames.truth, cam)
    return Frame(frames.images[cam], ctx, rest, moving)


@functools.cache
def first_us_for_cut(
    cut: float,
    cam: str = "b",
    distance: float = 0.5,
    speed: float = 55.0,
    vla: float = 12.0,
    profile: str = "study",
) -> float:
    """The time of the first flash after the launch for which a moving image has the cut part
    ``cut`` at the edge of the frame (a search in the truth, without a render)."""
    prof = profiles.PROFILES[profile]
    rig, geometry = profiles.unit(prof, distance)
    shot = _spec(speed, vla)
    best = (math.inf, 0.0)
    for first in np.arange(40.0, prof.period_us - 40.0, 4.0):
        truth = shot_truth(shot, geometry, rig, profiles.pattern(prof, LAUNCH_US, float(first)))
        for c in _circles(truth, cam)[1]:
            d = abs(classic.cut_part(*c, SHAPE) - cut)
            if d < best[0]:
                best = (d, float(first))
    assert best[0] < 0.01, f"no image with a cut of {cut}"
    return best[1]


def cut_image(f: Frame) -> tuple[float, float, float]:
    """The moving image of the frame that the edge cuts (the one with the smallest cut)."""
    cut = [c for c in f.moving if 0.0 < classic.cut_part(*c, f.image.shape) < 1.0]
    assert cut, "no cut image in the frame"
    return min(cut, key=lambda c: classic.cut_part(*c, f.image.shape))


def detect(f: Frame) -> tuple[BallObservation, ...]:
    return ClassicDetector().detect(f.image, f.context).balls


def alone(f: Frame) -> list[tuple[float, float, float]]:
    """The moving images that the frame does not cut and that are far from the ball at rest
    (not in its region)."""
    return [
        m
        for m in f.moving
        if classic.cut_part(*m, f.image.shape) == 0.0
        and math.hypot(m[0] - f.rest[0], m[1] - f.rest[1]) > 2.6 * f.rest[2]
    ]


def at(balls, c: tuple[float, float, float]) -> list[BallObservation]:
    """The observations within one radius of the truth circle."""
    return [b for b in balls if math.hypot(b.x - c[0], b.y - c[1]) < c[2]]


# ---------------------------------------------------------------- the cut part of a circle


def test_the_cut_part_of_a_circle() -> None:
    # Not cut: exactly 0 (the frame contains -0.5 to width - 0.5).
    assert classic.cut_part(100.0, 100.0, 50.0, SHAPE) == 0.0
    assert classic.cut_part(49.5, 400.0, 50.0, SHAPE) == 0.0
    assert classic.cut_part(1229.5, 49.5, 50.0, SHAPE) == 0.0
    assert classic.cut_part(49.4, 400.0, 50.0, SHAPE) > 0.0
    # The centre on the edge: half; at a corner: three quarters; outside: all.
    assert classic.cut_part(1279.5, 400.0, 50.0, SHAPE) == pytest.approx(0.5, abs=0.005)
    assert classic.cut_part(400.0, -0.5, 50.0, SHAPE) == pytest.approx(0.5, abs=0.005)
    assert classic.cut_part(1279.5, -0.5, 50.0, SHAPE) == pytest.approx(0.75, abs=0.005)
    assert classic.cut_part(1400.0, 400.0, 50.0, SHAPE) == 1.0
    # A segment: the height h of the part outside, area r^2 acos(1 - h/r) - (r - h) sqrt(...).
    r, h = 50.0, 20.0
    segment = r * r * math.acos(1.0 - h / r) - (r - h) * math.sqrt(2.0 * r * h - h * h)
    assert classic.cut_part(1279.5 - r + h, 400.0, r, SHAPE) == pytest.approx(
        segment / (math.pi * r * r), abs=0.003
    )
    # Values that are not numbers of a circle.
    assert classic.cut_part(math.nan, 0.0, 50.0, SHAPE) == 0.0
    assert classic.cut_part(0.0, 0.0, 0.0, SHAPE) == 0.0
    assert classic.cut_sigma_px(0.5, 60.0) == pytest.approx(classic.CUT_SIGMA_FRACTION * 30.0)
    assert classic.cut_sigma_px(0.0, 60.0) == 0.0


# ---------------------------------------------------------------- the centre of a cut image

#: (cut part, camera, distance, ball speed): the right edge. Camera B at 0.5 m is the case of
#: the benchmark (the circle of step 5 is 8 px to 11 px wrong, and the gate of the shift refused
#: the refinement above a cut of about 55 %).
CUT_CASES = [
    (0.20, "b", 0.5, 55.0),
    (0.45, "b", 0.5, 55.0),
    (0.60, "b", 0.5, 55.0),
    (0.66, "b", 0.5, 55.0),
    (0.66, "a", 0.5, 55.0),
    (0.66, "b", 0.7, 55.0),
    (0.40, "a", 0.7, 62.0),
]


@pytest.mark.parametrize(("cut", "cam", "distance", "speed"), CUT_CASES)
def test_a_cut_ball_image_up_to_the_limit_gets_its_centre(
    cut: float, cam: str, distance: float, speed: float
) -> None:
    f = frame(first_us_for_cut(cut, cam, distance, speed), cam, distance, speed)
    c = cut_image(f)
    assert classic.cut_part(*c, f.image.shape) == pytest.approx(cut, abs=0.01)
    (b,) = at(detect(f), c)
    err = math.hypot(b.x - c[0], b.y - c[1])
    print(f"\ncut {cut} camera {cam} {distance} m: error {err:.3f} px, radius {b.r - c[2]:+.3f}")
    # Measured on own renders: 0.46 px or less up to a cut of 70 % (section 7.3).
    assert b.refined and err < 0.6 and abs(b.r - c[2]) < 0.5
    # The uncertainty has the part of the cut, and the error is inside 3 x the uncertainty
    # with the floor of the position step (0.25 px).
    part = classic.cut_part(b.x, b.y, b.r, f.image.shape)
    assert part == pytest.approx(cut, abs=0.02)
    assert b.centre_sigma_px >= classic.cut_sigma_px(part, b.r) > 0.0
    assert err < 3.0 * max(b.centre_sigma_px, 0.25)
    # The other images of the frame do not change their quality.
    assert len(alone(f)) >= 2
    for other in alone(f):
        (o,) = at(detect(f), other)
        assert math.hypot(o.x - other[0], o.y - other[1]) < 0.45


@pytest.mark.parametrize(("cut", "cam"), [(0.76, "b"), (0.85, "b"), (0.78, "a"), (0.93, "b")])
def test_a_ball_image_cut_by_more_than_the_limit_gives_no_observation(cut: float, cam: str) -> None:
    f = frame(first_us_for_cut(cut, cam), cam)
    c = cut_image(f)
    balls = detect(f)
    assert not at(balls, c)
    # No observation of the frame is a circle with a cut part above the limit, and no cut
    # circle is the circle of step 5.
    for b in balls:
        part = classic.cut_part(b.x, b.y, b.r, f.image.shape)
        assert part <= classic.CUT_PART_MAX
        assert b.refined or part == 0.0


def test_the_limit_of_the_cut_part_at_its_two_sides(monkeypatch: pytest.MonkeyPatch) -> None:
    f = frame(first_us_for_cut(0.66, "b"), "b")
    c = cut_image(f)
    (b,) = at(detect(f), c)
    part = classic.cut_part(b.x, b.y, b.r, f.image.shape)
    monkeypatch.setattr(classic, "CUT_PART_MAX", part + 0.005)
    assert len(at(detect(f), c)) == 1
    monkeypatch.setattr(classic, "CUT_PART_MAX", part - 0.005)
    assert not at(detect(f), c)


#: Rendered images near the limit of the cut part (0.70): (cut part of the truth, camera,
#: distance, an observation). With the limit open, each one gives a refined circle with a cut
#: part on the same side of the limit as the truth (measured 0.688, 0.694, 0.706 and 0.712).
NEAR_LIMIT_CASES = [
    (0.69, "a", 0.5, True),
    (0.695, "b", 0.7, True),
    (0.705, "a", 0.5, False),
    (0.71, "b", 0.7, False),
]


@pytest.mark.parametrize(("cut", "cam", "distance", "given"), NEAR_LIMIT_CASES)
def test_the_limit_of_the_cut_part_near_its_value(
    monkeypatch: pytest.MonkeyPatch, cut: float, cam: str, distance: float, given: bool
) -> None:
    f = frame(first_us_for_cut(cut, cam, distance), cam, distance)
    (c,) = [m for m in f.moving if abs(classic.cut_part(*m, f.image.shape) - cut) < 0.01]
    assert bool(at(detect(f), c)) is given
    monkeypatch.setattr(classic, "CUT_PART_MAX", 1.0)
    (b,) = at(detect(f), c)
    part = classic.cut_part(b.x, b.y, b.r, f.image.shape)
    assert b.refined and abs(part - 0.70) < 0.015 and (part <= 0.70) is given
    assert math.hypot(b.x - c[0], b.y - c[1]) < 0.3


def _spy_refinements(monkeypatch: pytest.MonkeyPatch) -> list:
    calls: list = []
    original = shading.refine_circle

    def spy(image, x, y, r, **kwargs):
        out = original(image, x, y, r, **kwargs)
        calls.append(((x, y, r), out))
        return out

    monkeypatch.setattr(shading, "refine_circle", spy)
    return calls


def test_the_second_run_of_the_refinement_of_a_cut_image(monkeypatch: pytest.MonkeyPatch) -> None:
    f = frame(first_us_for_cut(0.66, "b"), "b")
    c = cut_image(f)
    calls = _spy_refinements(monkeypatch)
    (b,) = at(detect(f), c)
    mine = [k for k in calls if k[1] is not None and math.hypot(k[1].x - c[0], k[1].y - c[1]) < 3]
    # Two runs: the first moves more than the gate of the shift permits (the circle of step 5
    # of a cut image is too small and inside the frame), the second starts at its result.
    assert len(mine) == 2
    (start, first), (again, second) = mine
    shift = math.hypot(first.x - start[0], first.y - start[1])
    assert (
        shading.MAX_SHIFT_FRACTION * start[2] < shift <= classic.CUT_SHIFT_FRACTION_MAX * start[2]
    )
    assert math.hypot(start[0] - c[0], start[1] - c[1]) > 5.0  # the circle of step 5 is wrong
    assert again == (first.x, first.y, first.r)
    assert (b.x, b.y, b.r) == (second.x, second.y, second.r)
    assert math.hypot(second.x - first.x, second.y - first.y) <= classic.CUT_AGREE_PX
    # An image that is not cut has one run.
    whole = alone(f)[0]
    runs = [
        k
        for k in calls
        if k[1] is not None and math.hypot(k[1].x - whole[0], k[1].y - whole[1]) < 3
    ]
    assert len(runs) == 1
    # Without an agreement of the second run, and with a shift above its limit: no
    # observation. The circle of step 5 is not given (its error is far above its uncertainty).
    monkeypatch.setattr(classic, "CUT_AGREE_PX", -1.0)
    assert not at(detect(f), c)
    monkeypatch.undo()
    monkeypatch.setattr(classic, "CUT_SHIFT_FRACTION_MAX", shading.MAX_SHIFT_FRACTION)
    assert not at(detect(f), c)


def _runaway(monkeypatch: pytest.MonkeyPatch, fraction: float) -> list:
    """The first refinement of each circle gives its result moved by ``fraction`` x r to the
    right (as a refinement that runs away on an object that is not a ball). A run from another
    start (a second run) gives the true result. Returns the list of the starts."""
    original = shading.refine_circle
    starts: list = []
    moved: list = []

    def runaway(image, x, y, r, **kwargs):
        out = original(image, x, y, r, **kwargs)
        second = any(math.hypot(x - m[0], y - m[1]) < 1e-9 for m in moved)
        starts.append((x, y, second))
        if out is None or second:
            return out
        moved.append((out.x + fraction * r, out.y))
        return replace(out, x=out.x + fraction * r)

    monkeypatch.setattr(shading, "refine_circle", runaway)
    return starts


def test_the_gate_of_the_shift_stays_for_a_circle_that_the_frame_does_not_cut(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    f = frame(first_us_for_cut(0.45, "b"), "b")
    whole = alone(f)
    assert len(whole) >= 2
    # A refinement 0.25 r away. An image that is not cut: the refinement is refused as before,
    # with no second run, and the circle of step 5 is given. A cut image: the shift is above
    # the limit of the new path: no second run, no observation.
    starts = _runaway(monkeypatch, 0.25)
    balls = detect(f)
    for m in whole:
        (b,) = at(balls, m)
        assert not b.refined  # the circle of step 5
    assert not at(balls, cut_image(f))
    assert not any(second for _, _, second in starts)
    # A refinement 0.10 r away for the cut image: inside the limit of the shift of the new
    # path, thus a second run from the false result. It does not agree: no observation.
    monkeypatch.undo()
    starts = _runaway(monkeypatch, 0.10)
    balls = detect(f)
    c = cut_image(f)
    assert not at(balls, c)
    seconds = [s for s in starts if s[2]]
    assert (
        len(seconds) == 1 and math.hypot(seconds[0][0] - c[0], seconds[0][1] - c[1]) < 0.12 * c[2]
    )


def _patch_refinement(monkeypatch: pytest.MonkeyPatch, change) -> list:
    """``shading.refine_circle`` with ``change(second, start, result)`` applied to its result.
    ``second`` is true for a run from the result of an earlier run (the second run of step
    6b). Returns the list of (second, start, result) of each run."""
    original = shading.refine_circle
    calls: list = []
    given: list = []

    def patched(image, x, y, r, **kwargs):
        out = original(image, x, y, r, **kwargs)
        second = any(x == g[0] and y == g[1] and r == g[2] for g in given)
        out = change(second, (x, y, r), out)
        if out is not None:
            given.append((out.x, out.y, out.r))
        calls.append((second, (x, y, r), out))
        return out

    monkeypatch.setattr(shading, "refine_circle", patched)
    return calls


def _bad_fit(out):
    """``out`` with a fit ratio of 10 (more than ``FIT_RATIO_MAX``)."""
    return None if out is None else replace(out, robust_dn=40.0, noise_dn=4.0)


def _agreement_run(calls, start: tuple[float, float, float], f) -> bool:
    """True if ``start`` is a refinement with a fit ratio above ``FIT_RATIO_MAX`` of a saturated
    disc: the run of step 6a from it checks that it stays (version 1.8.0)."""
    outs = [o for _, _, o in calls if o is not None and (o.x, o.y, o.r) == start]
    return bool(outs) and all(
        o.fit_ratio > classic.FIT_RATIO_MAX
        and classic._disc_stats(f.image, o.x, o.y, o.r)[1] >= classic.SATURATED_FIT_FRACTION
        for o in outs
    )


def _at_start(c: tuple[float, float, float], start: tuple[float, float, float]) -> bool:
    return math.hypot(start[0] - c[0], start[1] - c[1]) < 0.5 * c[2]


def test_a_cut_circle_without_a_usable_refinement_gives_no_observation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The cut image (45 %) and an image that is not cut: first without a refinement, then with
    # a refinement that the gate of the fit ratio refuses. The image that is not cut gets the
    # circle of step 5 (refined false, as before 1.6.0). The cut image gets no observation: its
    # circle of step 5 (cut by the frame) is not given.
    f = frame(first_us_for_cut(0.45, "b"), "b")
    c, whole = cut_image(f), alone(f)[0]
    for change in (
        lambda second, s, out: None if _at_start(c, s) or _at_start(whole, s) else out,
        lambda second, s, out: _bad_fit(out) if _at_start(c, s) or _at_start(whole, s) else out,
    ):
        calls = _patch_refinement(monkeypatch, change)
        balls = detect(f)
        (w,) = at(balls, whole)
        assert not w.refined and math.hypot(w.x - whole[0], w.y - whole[1]) < 3.0
        assert not [b for b in balls if math.hypot(b.x - c[0], b.y - c[1]) < 1.5 * c[2]]
        starts = [s for _, s, _ in calls if _at_start(c, s)]
        assert starts and all(classic.cut_part(*s, f.image.shape) > 0.0 for s in starts)
        # No second run of a cut circle (step 6b). The run from a refinement that passed only
        # with the limit 6 of a saturated disc (step 6a, ``SATURATED_AGREE_FRACTION``) is the
        # only other run from a result; it is not a run of step 6b.
        assert not [s for second, s, _ in calls if second and not _agreement_run(calls, s, f)]
        monkeypatch.undo()


def test_no_observation_for_a_refinement_that_the_frame_cuts_from_a_circle_that_it_does_not_cut(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A ball image that the right edge cuts by 4 %: its circle of step 5 is smaller and inside
    # the frame (not cut). A refinement that moves it 0.35 r to the right (more than the limit
    # of the second run) is cut by the frame and passes the other gates: no observation, and
    # the circle of step 5 is not given (the second condition of the rule).
    f = frame(first_us_for_cut(0.04, "b"), "b")
    c = cut_image(f)

    def away(second, s, out):
        if out is None or not _at_start(c, s):
            return out
        return replace(out, x=out.x + 0.35 * s[2])

    calls = _patch_refinement(monkeypatch, away)
    balls = detect(f)
    starts = [s for _, s, _ in calls if _at_start(c, s)]
    assert len(starts) == 1 and classic.cut_part(*starts[0], f.image.shape) == 0.0
    (_, _, moved) = next(k for k in calls if _at_start(c, k[1]))
    assert classic.cut_part(moved.x, moved.y, moved.r, f.image.shape) > 0.0
    assert not [b for b in balls if math.hypot(b.x - c[0], b.y - c[1]) < 1.5 * c[2]]
    monkeypatch.undo()
    # A first refinement 0.22 r from the circle of step 5 (cut by the frame): a second run that
    # agrees with it (the same circle) but does not pass the gate of the fit ratio: no
    # observation, and the circle of step 5 is not given.

    def second_refused(second, s, out):
        if out is None:
            return out
        if second:
            return _bad_fit(replace(out, x=s[0], y=s[1], r=s[2]))
        if _at_start(c, s):
            return replace(out, x=s[0] + 0.22 * s[2], y=s[1], r=s[2])
        return out

    calls = _patch_refinement(monkeypatch, second_refused)
    balls = detect(f)
    (first,) = [k[2] for k in calls if not k[0] and _at_start(c, k[1])]
    assert classic.cut_part(first.x, first.y, first.r, f.image.shape) > 0.0
    assert len([k for k in calls if k[0]]) == 1
    assert not [b for b in balls if math.hypot(b.x - c[0], b.y - c[1]) < 1.5 * c[2]]
    # Without a change: the image has its refined centre.
    monkeypatch.undo()
    (b,) = at(detect(f), c)
    assert b.refined and math.hypot(b.x - c[0], b.y - c[1]) < 0.3


def _second_moved(dx: float, dr: float):
    """A change of the refinement: the second run gives the result of the first run (its
    start) moved by ``dx`` px in x and ``dr`` px in the radius."""

    def change(second, s, out):
        if not second or out is None:
            return out
        return replace(out, x=s[0] + dx, y=s[1], r=s[2] + dr)

    return change


def test_the_gates_of_the_second_run(monkeypatch: pytest.MonkeyPatch) -> None:
    # The cut image of 66 % has a second run (test above). Each gate of the second run at its
    # refusing side gives no observation.
    f = frame(first_us_for_cut(0.66, "b"), "b")
    c = cut_image(f)
    agree = 0.5  # the limit of the design (CUT_AGREE_PX)
    cases = {
        # The result of the second run does not pass the gate of the fit ratio.
        "second fit": lambda second, s, out: _bad_fit(out) if second else out,
        # The result of the first run does not pass it: no second run.
        "first fit": lambda second, s, out: (
            _bad_fit(out) if not second and _at_start(c, s) else out
        ),
        # The two runs do not agree: 1.1 x the limit in the centre, or in the radius.
        "centre": _second_moved(1.1 * agree, 0.0),
        "radius": _second_moved(0.0, 1.1 * agree),
    }
    for name, change in cases.items():
        calls = _patch_refinement(monkeypatch, change)
        assert not at(detect(f), c), name
        seconds = [k for k in calls if k[0]]
        assert len(seconds) == (0 if name == "first fit" else 1), name
        monkeypatch.undo()
    # 0.9 x the limit of the agreement: the observation is the result of the second run.
    for dx, dr in ((0.9 * agree, 0.0), (0.0, 0.9 * agree)):
        calls = _patch_refinement(monkeypatch, _second_moved(dx, dr))
        (b,) = at(detect(f), c)
        (_, start, second) = next(k for k in calls if k[0])
        assert (b.x, b.y, b.r) == (second.x, second.y, second.r)
        assert (b.x - start[0], b.r - start[2]) == pytest.approx((dx, dr))
        monkeypatch.undo()


@pytest.mark.parametrize("cut", [0.45, 0.66])
def test_the_part_of_the_uncertainty_of_a_cut_image(
    monkeypatch: pytest.MonkeyPatch, cut: float
) -> None:
    # The uncertainty of the centre and of the radius of a cut image: the uncertainty without the
    # part of the cut and 0.004 x cut part x r, root sum of squares (step 7; the value of the
    # design, CUT_SIGMA_FRACTION).
    f = frame(first_us_for_cut(cut, "b"), "b")
    c = cut_image(f)
    (b,) = at(detect(f), c)
    monkeypatch.setattr(classic, "CUT_SIGMA_FRACTION", 0.0)
    (b0,) = at(detect(f), c)
    assert (b0.x, b0.y, b0.r) == (b.x, b.y, b.r)
    part = classic.cut_part(b.x, b.y, b.r, f.image.shape)
    extra = 0.004 * part * b.r
    assert extra > 0.5 * b0.centre_sigma_px  # the part is not lost in the other parts
    assert b.centre_sigma_px == pytest.approx(math.hypot(b0.centre_sigma_px, extra), rel=1e-9)
    assert b.r_sigma_px == pytest.approx(math.hypot(b0.r_sigma_px, extra), rel=1e-9)


# ---------------------------------------------------------------- the other edges, the ball at rest


def test_a_steep_ball_cut_by_the_top_edge() -> None:
    # Camera A, the top edge. (In camera B the lit part of a ball at the top edge gives
    # fewer than 120 degrees of edge points: step 5 gives no circle, as before 1.6.0.)
    first = None
    prof = profiles.PROFILES["study"]
    rig, geometry = profiles.unit(prof, 0.5)
    for t in np.arange(40.0, prof.period_us - 40.0, 4.0):
        truth = shot_truth(_spec(30.0, 52.0), geometry, rig, profiles.pattern(prof, LAUNCH_US, t))
        cuts = [classic.cut_part(*c, SHAPE) for c in _circles(truth, "a")[1]]
        if any(0.45 < c < 0.6 for c in cuts):
            first = float(t)
            break
    assert first is not None
    f = frame(first, "a", 0.5, 30.0, 52.0)
    c = cut_image(f)
    assert c[1] - c[2] < -0.5 and c[0] + c[2] < 1279.0  # the top edge only
    (b,) = at(detect(f), c)
    assert b.refined and math.hypot(b.x - c[0], b.y - c[1]) < 0.3


@pytest.mark.parametrize("tee_x", [-0.10, -0.115])
def test_a_ball_at_rest_at_the_left_edge_is_accurate_or_not_given(tee_x: float) -> None:
    # The tee far behind the reference point: the left edge cuts the (saturated) ball at rest
    # in camera B.
    f = frame(900.0, "b", 0.5, 55.0, 12.0, "study", tee_x)
    part = classic.cut_part(*f.rest, f.image.shape)
    assert 0.0 < part < 1.0
    near = at(detect(f), f.rest)
    print(f"\ntee {tee_x}: cut {part:.2f}, observations {len(near)}")
    for b in near:
        err = math.hypot(b.x - f.rest[0], b.y - f.rest[1])
        assert b.refined and err < 3.0 * max(b.centre_sigma_px, 0.25), (err, b.centre_sigma_px)
        assert classic.cut_part(b.x, b.y, b.r, f.image.shape) <= classic.CUT_PART_MAX


# ---------------------------------------------------------------- objects that are not ball images


def _draw(image: np.ndarray, mask: np.ndarray, level: float, seed: int) -> np.ndarray:
    import cv2

    layer = cv2.GaussianBlur(mask.astype(np.float32), (0, 0), 0.8)
    noise = np.random.default_rng(seed).normal(0.0, 2.0, image.shape)
    out = np.maximum(image.astype(np.float64), layer * level + noise * (layer > 0.05))
    return np.clip(np.round(out), 0, 255).astype(np.uint8)


def _object_frame(kind: str, level: float) -> tuple[Frame, np.ndarray]:
    """A frame of a slow ball (no ball image near the right edge) with an object at the right
    edge that the edge cuts."""
    f = frame(900.0, "b", 0.5, 30.0, 14.0)
    h, w = f.image.shape
    yy, xx = np.mgrid[0:h, 0:w]
    r = f.rest[2]
    if kind == "bar":  # a bar of 1.2 r that leaves the frame
        mask = (np.abs(yy - 300.0) < 0.6 * r) & (xx > w - 3.0 * r)
    elif kind == "strip":  # a piece of a bright mat along the edge
        mask = (np.abs(yy - 300.0) < 2.5 * r) & (xx > w - 0.9 * r)
    elif kind == "head":  # a large round head, 2.4 r, more than half outside
        mask = (xx - (w + 0.6 * r)) ** 2 + (yy - 300.0) ** 2 < (2.4 * r) ** 2
    else:  # a slanted bar
        mask = (np.abs((yy - 300.0) - 0.6 * (xx - w)) < 0.7 * r) & (xx > w - 4.0 * r)
    return Frame(_draw(f.image, mask, level, 7), f.context, f.rest, f.moving), mask


@pytest.mark.parametrize("kind", ["bar", "strip", "head", "slanted"])
@pytest.mark.parametrize("level", [255.0, 170.0])
def test_an_object_at_the_edge_gives_no_ball_from_the_new_path(
    monkeypatch: pytest.MonkeyPatch, kind: str, level: float
) -> None:
    f, mask = _object_frame(kind, level)
    calls = _spy_refinements(monkeypatch)
    balls = detect(f)
    h, w = f.image.shape
    on_object = [
        b
        for b in balls
        if mask[
            max(0, int(b.y) - 5) : min(h, int(b.y) + 6),
            max(0, min(w - 1, int(b.x)) - 5) : min(w, int(b.x) + 6),
        ].any()
    ]
    # No ball observation at the object, and no refinement that the gate of the shift refuses
    # was used: each observation of a cut circle would be within the limits of the new path.
    assert not on_object, on_object
    # The ball images of the frame are found as without the object.
    for m in f.moving:
        (b,) = at(balls, m)
        assert math.hypot(b.x - m[0], b.y - m[1]) < 0.45
    assert calls  # the refinement ran (for the ball images)


# ---------------------------------------------------------------- step 10: the same ball image


def _obs(x: float, y: float, r: float, arc: float, confidence: float = 0.5) -> BallObservation:
    return BallObservation(
        camera="b",
        frame=0,
        x=x,
        y=y,
        r=r,
        confidence=confidence,
        centre_sigma_px=1.0,
        r_sigma_px=1.0,
        brightness=200.0,
        saturated_fraction=0.5,
        arc_deg=arc,
        merged=True,
        refined=True,
    )


def test_the_part_of_a_circle_outside_another_one() -> None:
    own = classic.own_part
    assert own(0.0, 0.0, 50.0, 200.0, 0.0, 50.0) == 1.0  # apart
    assert own(0.0, 0.0, 40.0, 5.0, 0.0, 50.0) == 0.0  # inside the larger one
    assert own(0.0, 0.0, 50.0, 5.0, 0.0, 40.0) == pytest.approx(1.0 - 0.64)  # around it
    assert own(0.0, 0.0, 50.0, 0.0, 0.0, 50.0) == 0.0
    # Two equal circles with the centres one radius apart: 1 - (2 pi / 3 - sqrt(3) / 2) / pi.
    assert own(0.0, 0.0, 50.0, 50.0, 0.0, 50.0) == pytest.approx(0.6090, abs=1e-4)
    # The limit of the rule for two equal circles: the centres 0.157 r apart.
    assert own(0.0, 0.0, 50.0, 0.157 * 50.0, 0.0, 50.0) == pytest.approx(0.0998, abs=1e-3)
    # The same for a circle and its mirror image, and for another direction.
    assert own(10.0, 20.0, 50.0, 10.0, 60.0, 45.0) == pytest.approx(
        own(0.0, 0.0, 50.0, 40.0, 0.0, 45.0)
    )


def _rule(
    balls: list[BallObservation], shifts: dict[int, float] | None = None
) -> list[BallObservation]:
    """``classic._without_same_image`` (a frame of 800 x 1280) with the shift of the refinement
    of each observation (px, by ``id``) and the record of the calls in ``_rule.calls``."""
    calls: list[tuple[int, int]] = []

    def shift(i: int, j: int) -> float:
        calls.append((i, j))
        assert shifts is not None
        return shifts[id(balls[i])]

    out = classic._without_same_image(balls, shift, SHAPE)
    _rule.calls = calls  # type: ignore[attr-defined]
    return out


def test_two_circles_of_one_ball_image_give_one_observation() -> None:
    # Circles that the frame does not cut: the circle with the larger arc stays, and the shift
    # of the refinement is not measured.
    rest = _obs(228.4, 574.5, 54.8, 264.0)
    first = _obs(288.0, 562.0, 55.0, 160.0)
    # The case of the benchmark (study, 0.5 m, camera B): a third circle inside the ball at
    # rest, through its top point, 9 px to 10 px smaller, with a smaller arc.
    inside = _obs(228.1, 565.0, 45.4, 163.0)
    assert _rule([inside, rest, first]) == [rest, first]
    assert _rule([rest, first, inside]) == [rest, first]
    # The case of a slow wedge (study-7, 0.5 m, record 74): a larger circle around the ball at
    # rest and a first image that it hides in part. The larger circle has the smaller arc: it
    # does not stay ("the larger" is not the rule).
    around = _obs(239.0, 575.5, 69.6, 129.0)
    assert classic.own_part(rest.x, rest.y, rest.r, around.x, around.y, around.r) < 0.10
    assert _rule([around, rest]) == [rest]
    # Equal arcs: the higher confidence stays.
    twin = replace(inside, arc_deg=rest.arc_deg, confidence=0.9)
    assert _rule([rest, twin]) == [twin]
    # Two images that are separate keep their two observations, also with a small arc.
    assert _rule([rest, first]) == [rest, first]
    assert _rule([]) == [] and _rule([rest]) == [rest]


def test_two_circles_of_one_ball_image_that_the_frame_cuts() -> None:
    # The case of the review of pull request #266 (finding F1; the test with the rendered frame
    # is below): the top edge cuts the true image by half, and the false circle inside it has
    # the larger arc of edge points (the frame removes a part of the outline). The circle whose
    # refinement with the pixels of the two circles moves less stays (measured: the false one
    # runs 14.9 px to the true one, the true one moves 0.44 px).
    true = _obs(571.8, -0.2, 58.1, 138.1)
    false = _obs(555.0, -1.0, 44.3, 151.9)
    assert classic.cut_part(true.x, true.y, true.r, SHAPE) > 0.0
    assert classic.own_part(false.x, false.y, false.r, true.x, true.y, true.r) < 0.10
    shifts = {id(true): 0.44, id(false): 14.9}
    assert _rule([false, true], shifts) == [true]
    assert sorted(_rule.calls) == [(0, 1), (1, 0)]  # type: ignore[attr-defined]
    assert _rule([true, false], shifts) == [true]
    # One cut circle of the two is enough (the false circle inside the frame).
    inner = _obs(571.8, 30.0, 29.6, 200.0)
    assert classic.cut_part(inner.x, inner.y, inner.r, SHAPE) == 0.0
    assert classic.own_part(inner.x, inner.y, inner.r, true.x, true.y, true.r) < 0.10
    assert _rule([inner, true], {id(true): 0.44, id(inner): 12.0}) == [true]
    # The gate of the shift of step 6a (0.15 r) at its two sides, for the circle that moves
    # less: else none of the two stays (measured in the benchmark sessions: two false circles
    # of one ball at rest moved 0.17 r and more).
    assert shading.MAX_SHIFT_FRACTION == 0.15
    for moved, stays in ((0.149, True), (0.151, False)):
        shifts = {id(true): moved * true.r, id(false): 0.3 * false.r}
        assert _rule([false, true], shifts) == ([true] if stays else [])
        assert _rule([true, false], shifts) == ([true] if stays else [])
    # A refinement without a result (an infinite shift) never stays.
    assert _rule([true, false], {id(true): math.inf, id(false): math.inf}) == []
    assert _rule([true, false], {id(true): math.inf, id(false): 1.0}) == [false]
    # A cut circle and a separate image: no shift is measured.
    far = _obs(700.0, 60.0, 55.0, 300.0)
    assert _rule([true, far], shifts) == [true, far]
    assert _rule.calls == []  # type: ignore[attr-defined]


def test_the_limit_of_the_same_ball_image() -> None:
    a = _obs(300.0, 400.0, 55.0, 300.0)
    # Two equal circles: the same image below 0.157 r between the centres (0.10 of the area),
    # two images above it.
    near = _obs(300.0 + 0.15 * 55.0, 400.0, 55.0, 150.0)
    far = _obs(300.0 + 0.165 * 55.0, 400.0, 55.0, 150.0)
    assert classic.own_part(near.x, near.y, near.r, a.x, a.y, a.r) < classic.MERGED_OWN_PART_MIN
    assert classic.own_part(far.x, far.y, far.r, a.x, a.y, a.r) > classic.MERGED_OWN_PART_MIN
    assert _rule([a, near]) == [a]
    assert _rule([a, far]) == [a, far]
    # A smaller circle that is 0.12 of its area outside the larger one is a separate image.
    # A smaller circle: the same image if less than 0.10 of its area is outside the larger one.
    for dy, same in ((19.0, True), (21.0, False)):
        small = _obs(300.0, 400.0 - dy, 45.0, 150.0)
        part = classic.own_part(small.x, small.y, small.r, a.x, a.y, a.r)
        assert (part < classic.MERGED_OWN_PART_MIN) is same and 0.06 < part < 0.14
        assert _rule([a, small]) == ([a] if same else [a, small])


def _top_cut_with_gain() -> tuple[np.ndarray, DetectContext, tuple[float, float, float]]:
    """The case of the review of pull request #266 (finding F1): a rendered frame (seed 960396,
    profile ``study``, 0.5 m, camera B), the rows above the centre of one moving image removed
    (the top edge cuts the image by half), and the grey levels times 1.7 (a brighter strobe:
    54 % of the false circle is saturated). Returns the image, the context and the truth
    circle of the cut image in the coordinates of the image."""
    prof = profiles.PROFILES["study"]
    rig, geometry = profiles.unit(prof, 0.5)
    shot = ShotSpec(
        ball_speed_mps=47.44761326163359,
        vla_deg=35.40556426453973,
        hla_deg=-3.784498047220552,
        launch_us=LAUNCH_US,
        ball_fixture_m=(0.023666743898370098, -0.02236392824664435, 0.030),
    )
    pattern = profiles.pattern(prof, shot.impact_us, 1409.326793115563)
    frames = render_shot(shot, geometry, rig, pattern, seed=960396, renderer=Renderer(rig))
    cams = synthetic_camera_calibration(rig)
    lo, hi = ball_radius_range_px(synthetic_session_calibration(geometry, rig), cams, "b")
    top = 354
    full = frames.images["b"]
    image = np.clip(np.round(full[top:].astype(np.float64) * 1.7), 0, 255).astype(np.uint8)
    lens = cams.cameras["b"]
    lens = replace(lens, cy_px=lens.cy_px - top, height_px=full.shape[0] - top)
    ctx = DetectContext("b", 0, len(pattern.flashes()), lo, hi, camera_model=lens)
    _, moving = _circles(frames.truth, "b")
    cut = [
        (x, y - top, r)
        for x, y, r in moving
        if 0.4 < classic.cut_part(x, y - top, r, image.shape) < 0.6
    ]
    assert len(cut) == 1
    return image, ctx, cut[0]


def test_the_true_image_stays_when_the_frame_cuts_it_and_a_false_circle_is_inside_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Detector 1.5.0 gave two refined circles for this image: the true one (0.08 px from the
    # truth, arc 138 degrees) and a false one inside it (16.8 px, radius 13.8 px too small, arc
    # 152 degrees). The rule of step 10 with the arc kept the false one. Here the frame cuts
    # the two circles: the circle whose refinement holds stays.
    image, ctx, c = _top_cut_with_gain()
    assert classic.cut_part(*c, image.shape) == pytest.approx(0.497, abs=0.005)
    balls = ClassicDetector().detect(image, ctx).balls
    near = [b for b in balls if math.hypot(b.x - c[0], b.y - c[1]) < 1.5 * c[2]]
    (b,) = near
    assert math.hypot(b.x - c[0], b.y - c[1]) < 0.5 and abs(b.r - c[2]) < 0.5
    # The detector applies the rule of step 10: without it, the two circles. Detector 1.8.0: the
    # refined circle of step 5 also replaces the false circle (``_replace_same_image``), thus
    # that rule is also removed here.
    monkeypatch.setattr(classic, "_without_same_image", lambda balls, *_: list(balls))
    monkeypatch.setattr(classic, "_replace_same_image", lambda *_: False)
    balls = ClassicDetector().detect(image, ctx).balls
    near = [b for b in balls if math.hypot(b.x - c[0], b.y - c[1]) < 1.5 * c[2]]
    assert len(near) == 2
    false = max(near, key=lambda b: math.hypot(b.x - c[0], b.y - c[1]))
    assert math.hypot(false.x - c[0], false.y - c[1]) > 10.0 and false.r < c[2] - 10.0
    assert classic.own_part(false.x, false.y, false.r, b.x, b.y, b.r) < 0.10


#: The first image after the ball at rest, in ball radii. (Below about 1 radius, step 10 does
#: not find the first image in each frame, with or without the rule: section 7.3.)
PAIR_CASES = [
    (1.0, "b", 0.5),
    (1.2, "b", 0.5),
    (0.6, "a", 0.5),
    (0.6, "b", 0.7),
    (1.0, "b", 0.7),
    (1.0, "a", 0.7),
]


@pytest.mark.parametrize(("d_r", "cam", "distance"), PAIR_CASES)
def test_the_ball_at_rest_and_a_first_image_that_overlaps_it_stay_two_images(
    d_r: float, cam: str, distance: float
) -> None:
    speed = 50.0
    f = frame(d_r * 0.021335 / speed * 1e6, cam, distance, speed)
    first = f.moving[0]
    assert math.hypot(first[0] - f.rest[0], first[1] - f.rest[1]) < 1.6 * f.rest[2]
    balls = detect(f)
    region = [b for b in balls if math.hypot(b.x - f.rest[0], b.y - f.rest[1]) < 2.6 * f.rest[2]]
    # One observation for the ball at rest and one for the first image, each at its truth;
    # no two observations of the region are the same image.
    (rest,) = at(region, (f.rest[0], f.rest[1], 0.25 * f.rest[2]))
    (moving,) = at(region, (first[0], first[1], 0.25 * first[2]))
    assert math.hypot(rest.x - f.rest[0], rest.y - f.rest[1]) < 3.0 * max(
        rest.centre_sigma_px, 0.25
    )
    assert math.hypot(moving.x - first[0], moving.y - first[1]) < 3.0 * max(
        moving.centre_sigma_px, 0.25
    )
    for i, a in enumerate(region):
        for b in region[i + 1 :]:
            assert (
                min(
                    classic.own_part(a.x, a.y, a.r, b.x, b.y, b.r),
                    classic.own_part(b.x, b.y, b.r, a.x, a.y, a.r),
                )
                >= classic.MERGED_OWN_PART_MIN
            )
