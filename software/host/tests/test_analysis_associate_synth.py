"""Tests of the associate step (vision-design.md section 8.2, task V4-T2, issue #84) with
rendered frames of the synthetic sets (``flopshot.synth``): the detector of task V4-T1 finds the
balls, the step associates them, and the render truth checks each ball image.

The shots are the shots of the ``ci`` size of the sets ``full-driver`` (56 and 60 m/s) and
``full-wedges`` (39.5 and 28 m/s), at the scale 0.25 of the ``ci`` size, for the default profile
(3 flashes, 1 before the impact, parallel cameras 0.10 m apart) and the study profile (7
flashes, 2 before the impact, cameras 0.25 m apart and turned toward each other), at 0.5 m and
0.7 m. The test uses the truth only to check the result.

A ball image is correct if the step gives it the flash number of the truth (a moving image) or
marks it as the ball at rest (the ball before the impact). Merged regions (two ball images in
one region) are not counted. An image that the step uses but that is not a ball image of the
shot counts as wrong.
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
def _rig(profile: str, distance_m: float):
    prof = profiles.PROFILES[profile]
    rig, geometry = profiles.unit(prof, distance_m, SCALE)
    return prof, rig, geometry, Renderer(rig)


@cache
def _render(profile: str, distance_m: float, shot_name: str, objects: str):
    prof, rig, geometry, renderer = _rig(profile, distance_m)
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


def _run(profile, distance_m, shot_name, objects="none", drop=None, impact=False) -> Outcome:
    dets, flashes, cal, sizes, truth = _render(profile, distance_m, shot_name, objects)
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
    impact_us = LAUNCH_US if impact else None
    result = associate(dets, flashes, cal, image_sizes=sizes, impact_us=impact_us)
    out = _score(result, dets, truth)
    print(
        f"{profile} {distance_m} m {shot_name} {objects} drop={drop} impact={impact}: "
        f"{out.good}/{out.total} ambiguous={out.ambiguous} at_rest={out.at_rest}"
    )
    for line in out.lines:
        print("   ", line)
    return out


# The cases and the results of the step at the time of task V4-T2. "all": all ball images
# correct. "ambiguous": no camera finds the ball at rest (the detector does not separate it from
# the tee and the mat, or the first image after the impact is in one region with it), some flash
# numbers are wrong, and the step reports ``ambiguous``.
# "none": fewer than 2 separate moving images in each camera (3 flashes, 1 before the impact,
# and a merged first image): the step associates nothing (no wrong number).
CASES = [
    ("default", 0.5, "driver-56", "all"),
    ("default", 0.5, "driver-60", "none"),
    ("default", 0.5, "wedge-40", "all"),
    ("default", 0.5, "wedge-28", "none"),
    ("default", 0.7, "driver-56", "all"),
    ("default", 0.7, "driver-60", "none"),
    ("default", 0.7, "wedge-40", "all"),
    ("default", 0.7, "wedge-28", "none"),
    ("study", 0.5, "driver-56", "ambiguous"),
    ("study", 0.5, "driver-60", "ambiguous"),
    ("study", 0.5, "wedge-40", "ambiguous"),
    ("study", 0.5, "wedge-28", "all"),
    ("study", 0.7, "driver-56", "all"),
    ("study", 0.7, "driver-60", "all"),
    ("study", 0.7, "wedge-40", "all"),
    ("study", 0.7, "wedge-28", "all"),
]


def _check(out: Outcome, expect: str) -> None:
    if expect == "all":
        assert out.good == out.total, out.lines
        assert out.total > 0
    elif expect == "ambiguous":
        assert out.ambiguous, out.lines
        assert not any("not a ball image" in line for line in out.lines)
    elif expect == "none":
        assert out.good <= out.total
        assert all("got None" in line for line in out.lines), out.lines
    else:
        raise AssertionError(expect)


@pytest.mark.parametrize(("profile", "distance_m", "shot_name", "expect"), CASES)
def test_the_ball_images_get_the_flash_numbers_of_the_truth(profile, distance_m, shot_name, expect):
    _check(_run(profile, distance_m, shot_name), expect)


@pytest.mark.parametrize(
    ("shot_name", "expect"),
    # driver-60: the image of the first flash after the impact is not found (not separate from
    # the tee and the mat); an image of that flash or of the flash after the last image are
    # almost equally probable: ambiguous.
    [("driver-56", "all"), ("driver-60", "ambiguous"), ("wedge-40", "all")],
)
def test_the_impact_time_of_the_microphone_gives_the_flash_numbers_without_the_ball_at_rest(
    shot_name, expect
):
    # The study profile at 0.5 m: the detector does not find the ball at rest. The impact time
    # (here the exact launch time of the truth) fixes the first flash number.
    _check(_run("study", 0.5, shot_name, impact=True), expect)


def test_a_missed_ball_image_in_one_camera_does_not_change_the_other_images():
    out = _run("study", 0.7, "driver-56", drop=4)
    assert out.good == out.total, out.lines


@pytest.mark.parametrize(
    ("profile", "distance_m", "expect"),
    [("default", 0.5, "ambiguous"), ("study", 0.7, "all")],
)
def test_round_bright_static_objects_are_not_ball_images_of_the_shot(profile, distance_m, expect):
    # The background of the set ``difficult-round``: a wall, edges and five spheres, three of
    # them near the ball (``plan.NEAR_ROUND_OBJECTS``). The spheres get the light of all the
    # flashes: they are as bright as a ball at rest or brighter.
    out = _run(profile, distance_m, "driver-56", objects="round")
    assert not any("not a ball image" in line for line in out.lines), out.lines
    _check(out, expect)
