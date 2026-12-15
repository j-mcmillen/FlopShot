"""Tests of the associate step (vision-design.md section 8.2, task V4-T2, issue #84) with
rendered frames of the synthetic sets (``flopshot.synth``): the detector of task V4-T1 finds the
balls, the step associates them, and the render truth checks each ball image.

The shots are the shots of the ``ci`` size of the sets ``full-driver`` (56 and 60 m/s) and
``full-wedges`` (39.5 and 28 m/s), at the scale 0.25 of the ``ci`` size, for the default profile
(3 flashes, 1 before the impact, parallel cameras 0.10 m apart) and the two flash patterns of
the study (cameras 0.25 m apart and turned toward each other, 2 flashes before the impact): the
profile ``study`` (8 flashes 1750 us apart since pull request #170) and the profile ``study-7``
(7 flashes 2000 us apart, the profile ``study`` before pull request #170), at 0.5 m and 0.7 m.
The choice of the pattern is open (vision-design.md section 5.1): the study cases run on the
two profiles, each with the counts ``at_least`` measured on that profile (issue #190). A few
cases also at the full size (2 to 3 s each for the render and the detector). The test uses the
truth only to check the result.

A ball image is correct if the step gives it the flash number of the truth (a moving image) or
marks it as the ball at rest (the ball before the impact). Merged regions (two ball images in
one region) are not counted. An image that the step uses but that is not a ball image of the
shot counts as wrong.

The tests are rules, not a snapshot of the results (F3 of the review of PR #174):

1. No wrong flash number without ``ambiguous``.
2. The number of correct labels is at least the value measured with the detector 1.2.0 for that
   case (a better detector or step can give more).
3. A result with ``ambiguous`` says why (``Association.reasons``).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from functools import cache

import pytest

from flopshot.analysis.associate import associate
from flopshot.analysis.calibration import ball_radius_range_px
from flopshot.analysis.detect import ClassicDetector, DetectContext
from flopshot.analysis.types import Flash, FrameDetections
from flopshot.synth import Renderer, ShotSpec, render_shot
from flopshot.synth.calibration import (
    synthetic_camera_calibration,
    synthetic_session_calibration,
)
from flopshot.synth.objects.background import make_background
from flopshot.synth.sets import plan, profiles
from flopshot.synth.sets.build import BALL_Z_M, scene_options

SCALE = 0.25
LAUNCH_US = 1_000_000.0
DETECTOR = ClassicDetector()


@cache
def _shots() -> dict[str, plan.ShotPlan]:
    driver = [s for p in plan.plan_set("full-driver", "ci") for s in p.shots]
    wedges = [s for p in plan.plan_set("full-wedges", "ci") for s in p.shots]
    return {
        "driver-56": driver[0],
        "driver-60": driver[1],
        "wedge-40": wedges[0],
        "wedge-28": wedges[1],
    }


@dataclass
class Outcome:
    good: int
    total: int
    ambiguous: bool
    at_rest: dict[str, bool]
    lines: list[str]


@cache
def _rig(profile: str, distance_m: float, scale: float):
    prof = profiles.PROFILES[profile]
    rig, geometry = profiles.unit(prof, distance_m, scale)
    return prof, rig, geometry, Renderer(rig)


@cache
def _render(profile: str, distance_m: float, shot_name: str, objects: str, scale: float = SCALE):
    prof, rig, geometry, renderer = _rig(profile, distance_m, scale)
    sp = _shots()[shot_name]
    shot = ShotSpec(
        ball_speed_mps=sp.ball_speed_mps,
        vla_deg=sp.vla_deg,
        hla_deg=sp.hla_deg,
        launch_us=LAUNCH_US,
        spin_rate_rpm=sp.spin_rate_rpm,
        spin_axis_deg=sp.spin_axis_deg,
        club_speed_mps=sp.club_speed_mps,
        ball_fixture_m=(sp.tee_x_m, sp.tee_y_m, BALL_Z_M),
    )
    lo, top = plan.DEFAULT_WINDOW_US[0], float(prof.period_us - 100)
    pat = profiles.pattern(prof, LAUNCH_US, lo + sp.phase * (top - lo))
    extra = ()
    if objects != "none":
        extra = (make_background(geometry, scene_options(objects).background),)
    seed = 1000 + 17 * sorted(_shots()).index(shot_name) + round(distance_m * 10)
    frames = render_shot(shot, geometry, rig, pat, seed=seed, renderer=renderer, extra=extra)
    cal = synthetic_camera_calibration(rig)
    session = synthetic_session_calibration(geometry, rig)
    flashes = tuple(Flash(f.frame, f.flash, f.start_us, f.t_us, f.width_us) for f in pat.flashes())
    dets = []
    sizes = {}
    for cam in ("a", "b"):
        lo_r, hi_r = ball_radius_range_px(session, cal, cam)
        ctx = DetectContext(cam, 0, len(flashes), lo_r, hi_r, camera_model=cal.cameras[cam])
        dets.append(DETECTOR.detect(frames.images[cam], ctx))
        h, w = frames.images[cam].shape
        sizes[cam] = (w, h)
    return dets, flashes, cal, sizes, frames.truth


def _score(result, dets: list[FrameDetections], truth) -> Outcome:
    good = total = 0
    lines = []
    for d in dets:
        cam = d.camera
        labels = {id(i.obs): i.flash for i in result.moving[cam]}
        rest = result.at_rest[cam]
        rest_id = id(rest.obs) if rest is not None else None
        images = [(f.flash.flash, f.images[cam], f.at_rest) for f in truth.flashes]
        for b in d.balls:
            flash, proj, at_rest = min(
                images, key=lambda t: math.hypot(b.x - t[1].outline_x_px, b.y - t[1].outline_y_px)
            )
            used = id(b) in labels or id(b) == rest_id
            if (
                math.hypot(b.x - proj.outline_x_px, b.y - proj.outline_y_px)
                > 0.5 * proj.outline_r_px
            ):
                if used:
                    total += 1
                    lines.append(f"{cam} ({b.x:.0f},{b.y:.0f}) is not a ball image but is used")
                continue
            if b.merged and not used:
                continue
            total += 1
            got = "rest" if id(b) == rest_id else labels.get(id(b))
            want = "rest" if at_rest else flash
            if got == want:
                good += 1
            else:
                lines.append(f"{cam} ({b.x:.0f},{b.y:.0f}) truth {want} got {got}")
    at_rest = {c: result.at_rest[c] is not None for c in ("a", "b")}
    return Outcome(good, total, result.ambiguous, at_rest, lines)


def _run(
    profile, distance_m, shot_name, objects="none", drop=None, impact=False, scale=SCALE
) -> tuple[Outcome, object]:
    dets, flashes, cal, sizes, truth = _render(profile, distance_m, shot_name, objects, scale)
    if drop is not None:
        # A missed ball image in one camera: the moving image of flash ``drop`` of camera B.
        proj = next(f.images["b"] for f in truth.flashes if f.flash.flash == drop)
        b = dets[1]
        kept = tuple(
            o
            for o in b.balls
            if math.hypot(o.x - proj.outline_x_px, o.y - proj.outline_y_px)
            > 0.5 * proj.outline_r_px
        )
        assert len(kept) == len(b.balls) - 1, "the image to drop is not in the detections"
        dets = [dets[0], replace(b, balls=kept)]
    # A realistic microphone time (F3 of the review): the impact is half the contact time
    # (225 us) before the launch.
    impact_us = LAUNCH_US - 225.0 if impact else None
    result = associate(dets, flashes, cal, image_sizes=sizes, impact_us=impact_us)
    out = _score(result, dets, truth)
    print(
        f"{profile} {distance_m} m {shot_name} {objects} drop={drop} impact={impact} "
        f"scale={scale}: {out.good}/{out.total} ambiguous={out.ambiguous} "
        f"reasons={result.reasons} at_rest={out.at_rest}"
    )
    for line in out.lines:
        print("   ", line)
    return out, result


#: ``reasons`` of ``_check``: no flag is expected (no reason, not ``ambiguous``).
NO_FLAG = "no flag"
#: ``reasons`` of ``_check``: a flag is possible, with any reasons (rule 3 only: a flag says why).
ANY_FLAG = "any flag"


def _check(
    out: Outcome,
    result,
    at_least: int,
    reasons: tuple[str, ...] | str = ANY_FLAG,
    exactly: int | None = None,
) -> None:
    """The three rules of the module docstring. ``reasons``: ``NO_FLAG``; ``ANY_FLAG``; or the
    codes that must be in ``result.reasons`` (the measured cause of the flag). ``exactly``: the
    known number of ball images that the step must label, each one correct (review of pull
    request #266, finding F2: ``at_least`` alone accepts a false observation more)."""
    wrong = [line for line in out.lines if "got None" not in line]
    # Rule 1: no wrong flash number (and no image that is not a ball) without the flag.
    assert out.ambiguous or not wrong, wrong
    # Rule 2: at least the measured number of correct labels.
    assert out.good >= at_least, out.lines
    # Rule 3: a flag says why.
    assert out.ambiguous == bool(result.reasons)
    if reasons == NO_FLAG:
        assert not out.ambiguous and not result.reasons, result.reasons
    elif reasons != ANY_FLAG:
        assert isinstance(reasons, tuple) and reasons
        assert set(reasons) <= set(result.reasons), result.reasons
    if exactly is not None:
        assert out.good == out.total == exactly, (out.good, out.total, out.lines)


# The cases, the correct labels measured with the detector 1.2.0 (scale 0.25), the reasons of
# the flag, and the exact count. The detector 1.2.0 gives a merged circle for each ball image of a
# region (the ball at rest and the first image after the impact), and it finds the ball at rest of
# the study profile at 0.5 m. Why the flags:
# - default 0.5 and 0.7 wedge-28: before detector 1.5.0, the images that overlap were missed
#   ("unused-on-path" and "no-line"); step 12 of 1.5.0 finds them: 6 of 6, no flag.
# - default 0.7 driver-60: before detector 1.6.0, the region of the ball at rest gave a third
#   circle (2 px from the ball at rest, a smaller radius); the circle not used was on the path:
#   6 of 6 with "unused-on-path". Step 10 of 1.6.0 gives one observation for one ball image
#   (issue #241): 5 of 5, no flag (``NO_FLAG`` and ``exactly``: the 6 of 6 of before fails).
# - study 0.5 driver-56 and driver-60: the ball at rest is saturated (a lower limit of the
#   flashes at rest only) and the last images are outside the image: the flash numbers shifted
#   by one are as good ("rival"). The impact time of the microphone fixes them (test below).
# ``NO_FLAG``: measured with no flag (detector 1.6.0, 14 December 2026; before the review of pull
# request #266 the empty tuple of these rows tested nothing). ``exactly``: the count where the
# number of the ball images that the score counts is known: the count of ``at_least`` is all of
# them (measured: each one correct); ``None`` where the present count is more than ``at_least``
# (study 0.5 m driver-56, and wedge-28 of the two study profiles at 0.5 m and of ``study`` at
# 0.7 m: one more image than the measurement of ``at_least``).
# The counts of the two study profiles are the present counts, measured on 12 December 2026
# (settings 0.5.2); they are not calculated from the pattern. With 8 flashes each case has the
# same count as with 7 flashes, or 1 or 2 more (one more image in each camera, if it is in the
# image), and the same flags.
CASES = [
    ("default", 0.5, "driver-56", 6, NO_FLAG, 6),
    ("default", 0.5, "driver-60", 5, NO_FLAG, 5),
    ("default", 0.5, "wedge-40", 6, NO_FLAG, 6),
    ("default", 0.5, "wedge-28", 6, NO_FLAG, 6),
    ("default", 0.7, "driver-56", 6, NO_FLAG, 6),
    ("default", 0.7, "driver-60", 5, NO_FLAG, 5),
    ("default", 0.7, "wedge-40", 6, NO_FLAG, 6),
    ("default", 0.7, "wedge-28", 6, NO_FLAG, 6),
    ("study", 0.5, "driver-56", 8, ("rival",), None),
    ("study", 0.5, "driver-60", 9, ("rival",), 9),
    ("study", 0.5, "wedge-40", 14, NO_FLAG, 14),
    ("study", 0.5, "wedge-28", 13, NO_FLAG, None),
    ("study", 0.7, "driver-56", 13, NO_FLAG, 13),
    ("study", 0.7, "driver-60", 12, NO_FLAG, 12),
    ("study", 0.7, "wedge-40", 14, NO_FLAG, 14),
    ("study", 0.7, "wedge-28", 13, NO_FLAG, None),
    ("study-7", 0.5, "driver-56", 8, ("rival",), 8),
    ("study-7", 0.5, "driver-60", 9, ("rival",), 9),
    ("study-7", 0.5, "wedge-40", 12, NO_FLAG, 12),
    ("study-7", 0.5, "wedge-28", 11, NO_FLAG, None),
    ("study-7", 0.7, "driver-56", 11, NO_FLAG, 11),
    ("study-7", 0.7, "driver-60", 11, NO_FLAG, 11),
    ("study-7", 0.7, "wedge-40", 12, NO_FLAG, 12),
    ("study-7", 0.7, "wedge-28", 12, NO_FLAG, 12),
]


@pytest.mark.parametrize(
    ("profile", "distance_m", "shot_name", "at_least", "reasons", "exactly"), CASES
)
def test_the_ball_images_get_the_flash_numbers_of_the_truth(
    profile, distance_m, shot_name, at_least, reasons, exactly
):
    _check(*_run(profile, distance_m, shot_name), at_least, reasons, exactly)


@pytest.mark.parametrize(
    ("profile", "distance_m", "shot_name", "at_least", "reasons", "exactly"),
    [
        # Full size (2 s to 4.5 s each for the render and the detector). The flags and the
        # counts as measured on 14 December 2026 (detector 1.6.0).
        ("default", 0.5, "driver-56", 6, NO_FLAG, 6),
        ("study", 0.5, "driver-56", 10, ("rival",), 10),
        ("study", 0.7, "driver-56", 13, NO_FLAG, 13),
        ("study-7", 0.5, "driver-56", 8, ("rival",), 8),
        ("study-7", 0.7, "driver-56", 11, NO_FLAG, 11),
    ],
)
def test_the_rules_hold_at_the_full_size(
    profile, distance_m, shot_name, at_least, reasons, exactly
):
    _check(*_run(profile, distance_m, shot_name, scale=1.0), at_least, reasons, exactly)


@pytest.mark.parametrize(
    ("profile", "shot_name", "at_least"),
    [
        ("study", "driver-56", 10),
        ("study", "driver-60", 9),
        ("study", "wedge-40", 14),
        ("study", "wedge-28", 13),
        ("study-7", "driver-56", 8),
        ("study-7", "driver-60", 9),
        ("study-7", "wedge-40", 12),
        ("study-7", "wedge-28", 11),
    ],
)
def test_the_study_profile_at_0_5_m_works_on_rendered_frames(profile, shot_name, at_least):
    # The purpose of the detector 1.2.0: the ball at rest in front of the bright mat is found in
    # the two cameras. Without a hint the wedges are correct without a flag, and the drivers
    # are correct with the flag "rival" only (see CASES). The impact time of the microphone
    # (225 us before the launch, a window of +-600 us) fixes the flash numbers of the drivers:
    # all four shots correct without a flag. The same with the two flash patterns. (With the
    # limits of settings 0.5.1, wedge-28 of the profile ``study`` had ``search-limit``: pull
    # request #185, item 7. Settings 0.5.2 removed it.)
    out, result = _run(profile, 0.5, shot_name)
    assert out.at_rest == {"a": True, "b": True}
    assert set(result.reasons) <= {"rival"}
    out, result = _run(profile, 0.5, shot_name, impact=True)
    _check(out, result, at_least, NO_FLAG)
    assert out.good == out.total, out.lines


@pytest.mark.parametrize("shot_name", ["driver-56", "driver-60"])
def test_the_rivals_of_a_saturated_ball_at_rest_are_shifts_of_the_flash_numbers(shot_name):
    # Issue #231 (section 8.8): the step gives the rival assignments in
    # ``Association.rivals``. For the drivers of the study profile at 0.5 m each rival has the
    # same images in each camera, each flash number moved by the same number of flashes (one
    # or more flashes at rest more or less), and the same ball at rest.
    _, result = _run("study", 0.5, shot_name)
    assert result.reasons == ("rival",)
    assert result.rivals and result.rivals_complete
    for rival in result.rivals:
        assert rival.flashes_at_rest is None and rival.rivals == ()
        shifts = set()
        for cam in ("a", "b"):
            assert rival.at_rest[cam] is not None
            assert rival.at_rest[cam].obs is result.at_rest[cam].obs
            mine = {id(m.obs): m.flash for m in result.moving[cam]}
            theirs = {id(m.obs): m.flash for m in rival.moving[cam]}
            assert mine.keys() == theirs.keys()
            shifts |= {theirs[k] - mine[k] for k in mine}
        assert len(shifts) == 1 and shifts != {0}, shifts
        (shift,) = shifts
        assert {p.flash for p in rival.pairs} == {p.flash + shift for p in result.pairs}


@pytest.mark.parametrize(("profile", "at_least"), [("study", 12), ("study-7", 10)])
def test_a_missed_ball_image_in_one_camera_does_not_change_the_other_images(profile, at_least):
    out, result = _run(profile, 0.7, "driver-56", drop=4)
    _check(out, result, at_least, NO_FLAG)


@pytest.mark.parametrize(
    # Measured with the detector 1.2.0: default 6 of 6 (flagged "unused-on-path": a merged
    # circle of a sphere is near the path), study-7 10 of 10 (one ball image is covered by a
    # sphere), study (8 flashes) 12 of 12. The ball images merged with a sphere are merged
    # circles: moving images now. The flags as measured on 14 December 2026 (detector 1.6.0):
    # default 0.5 had "unused-on-path" (1 false static object circle). Detector 1.6.1 (analytic
    # geometry derivatives in step 6a) refuses that static circle, giving NO_FLAG (6 of 6).
    ("profile", "distance_m", "at_least", "reasons"),
    [
        ("default", 0.5, 6, NO_FLAG),
        ("study", 0.7, 12, NO_FLAG),
        ("study-7", 0.7, 10, NO_FLAG),
    ],
)
def test_round_bright_static_objects_are_not_ball_images_of_the_shot(
    profile, distance_m, at_least, reasons
):
    # The background of the set ``difficult-round``: a wall, edges and five spheres, three of
    # them near the ball (``plan.NEAR_ROUND_OBJECTS``). The spheres get the light of all the
    # flashes: they are as bright as a ball at rest or brighter.
    out, result = _run(profile, distance_m, "driver-56", objects="round")
    assert not any("not a ball image" in line for line in out.lines), out.lines
    _check(out, result, at_least, reasons)
