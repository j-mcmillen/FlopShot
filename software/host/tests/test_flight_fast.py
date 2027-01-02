"""Tests of the flight fit with fast balls and few ball images (issue #692, vision-design.md
sections 8.2 and 8.4): rendered shots of the stream mode (``flopshot.synth.fast``). The truth of the
render is only for the comparison."""

from __future__ import annotations

from dataclasses import replace
from functools import cache

import numpy as np
import pytest

from flopshot.analysis import AnalysisInput, AnalysisResult, analyse_record
from flopshot.analysis.flight import Solution, record_pictures, solve_shot
from flopshot.analysis.flight.engine import launch_shifts, rest_missing, unused_between
from flopshot.analysis.flight.pictures import Pictures
from flopshot.analysis.flight.result import judge
from flopshot.analysis.reference import angles_of
from flopshot.analysis.settings import AnalysisSettings
from flopshot.storage.model import Labels
from flopshot.synth.fast import LAUNCH_US, FastShot, MadeShot, make

#: No flash before the launch: no picture shows the ball at rest.
AWAY_3 = FastShot(65.0, 14.0, 2.0, 2000, 1000.0, 3, club_flashes=False, seed=11)
AWAY_2 = FastShot(65.0, 14.0, 2.0, 2000, 1000.0, 2, club_flashes=False, seed=109)
#: Club flashes before the launch light the ball at rest.
REST_2 = FastShot(65.0, 16.67, 5.47, 1500, 1000.0, 2, distance_m=0.643, seed=17)
REST_4 = FastShot(70.0, 11.0, -2.0, 1500, 1000.0, 4, seed=14)
SLOW_4 = FastShot(42.0, 14.0, 1.0, 1500, 1000.0, 4, seed=15)
#: The first flash comes during the contact with the club.
CONTACT = FastShot(55.0, 22.5, -3.3, 2000, 0.0, 4, club=True, club_flashes=False, seed=57)

CONTACT_V2 = FastShot(
    ball_speed_mps=66.0,
    vla_deg=21.28,
    hla_deg=3.4,
    period_us=2000,
    first_us=41,
    images=0,
    distance_m=0.677,
    club=True,
    club_flashes=False,
    seed=52076,
    unit="v2",
    along_m=-0.002,
)


@cache
def made(shot: FastShot) -> MadeShot:
    out = make(shot)
    assert out is not None
    return out


def solve(shot: FastShot, pictures: Pictures | None = None) -> Solution:
    m = made(shot)
    return solve_shot(
        pictures or record_pictures(m.record, None), m.cameras, m.session, scale_sigma_ratio=0.0
    )


def errors(shot: FastShot, solution: Solution) -> tuple[float, float, float]:
    """The errors of the speed (a part of 1), the VLA and the HLA (degrees)."""
    v = solution.result.fit.v_unit_mps
    assert v is not None, solution.result.fit
    speed, vla, hla = angles_of(made(shot).session.R_unit_fixture.T @ v)
    assert hla is not None
    return speed / shot.ball_speed_mps - 1.0, vla - shot.vla_deg, hla - shot.hla_deg


def check(shot: FastShot, solution: Solution, flashes: int) -> None:
    fit = solution.result.fit
    assert (fit.status, fit.reason, fit.model) == ("ok", None, "straight")
    assert fit.n_positions == flashes
    speed, vla, hla = errors(shot, solution)
    assert abs(speed) < 0.005 and abs(vla) < 0.2 and abs(hla) < 0.4


@pytest.mark.parametrize(("shot", "flashes"), [(AWAY_3, 3), (AWAY_2, 2)])
def test_the_first_ball_in_flight_is_not_the_ball_at_rest(shot: FastShot, flashes: int) -> None:
    """Each image counts as an image in flight, and the launch time is not known. Before, the first
    image was the "ball at rest", and the launch time was the time of a flash."""
    solution = solve(shot)
    check(shot, solution, flashes)
    assert solution.result.fit.launch_us is None
    assert solution.result.positions.at_rest is None


def test_a_ball_at_rest_in_the_pictures_gives_the_launch_time() -> None:
    solution = solve(REST_4)
    check(REST_4, solution, 4)
    assert solution.result.fit.launch_us == pytest.approx(LAUNCH_US, abs=60.0)
    assert solution.candidates[0].rest_sure


def test_a_dark_place_of_the_ball_at_rest_excludes_a_launch_time() -> None:
    """Two images can have the flashes 0 and 1, or 2 and 3. With 2 and 3, the picture of camera B
    must show the ball at rest at the flashes 0 and 1."""
    solution = solve(REST_2)
    check(REST_2, solution, 2)
    assert solution.result.fit.launch_us == pytest.approx(LAUNCH_US, abs=60.0)
    ctx, best = solution.context, solution.candidates[0]
    assert ctx is not None
    assert launch_shifts(ctx.shot, best) == []
    assert rest_missing(ctx.shot, best, best.path.t0) == 0
    assert rest_missing(ctx.shot, best, best.path.t0 + 0.003) > 0


def test_the_contact_with_the_club_does_not_change_the_path() -> None:
    """At the first flash the ball is still at the club face, thus not on the line of its flight.
    With that image the speed was 0.7 % to 1.4 % wrong."""
    solution = solve(CONTACT)
    check(CONTACT, solution, 3)


# ---------------------------------------------------------------- two flashes


def analyse(shot: FastShot) -> AnalysisResult:
    m = made(shot)
    return analyse_record(
        AnalysisInput(
            record=m.record,
            record_dir=None,
            labels=Labels(),
            camera_calibration=m.cameras,
            session_calibration=m.session,
        )
    )


def test_two_flashes_give_an_estimated_speed_and_measured_angles() -> None:
    """The dark place between the two images excludes another flash spacing only if each flash gave
    light: the speed is not ``measured``. The direction does not depend on it."""
    result = analyse(AWAY_2)
    values = result.quality.values
    assert result.fit is not None and result.fit.checks.spacing_from_dark
    assert values["ball_speed_mps"].status == "estimated"
    assert values["ball_speed_mps"].value == pytest.approx(65.0, rel=0.005)
    assert values["vla_deg"].status == "measured"
    (flag,) = [f for f in result.quality.flags if f.name == "few_ball_images"]
    assert "two flashes" in flag.text


def test_two_flashes_without_a_ball_at_rest_do_not_give_a_measured_speed() -> None:
    """Nothing shows if the club touched the ball at the first flash. Also if the two images are
    in different pictures, where no other flash spacing is possible."""
    result = analyse(replace(AWAY_2, seed=12))
    assert result.fit is not None and result.fit.ok
    assert result.fit.checks.contact_possible and not result.fit.checks.spacing_from_dark
    for key in ("ball_speed_mps", "hla_deg"):
        assert result.quality.values[key].status == "estimated", key


def test_a_contact_that_the_residuals_do_not_show_is_in_the_uncertainty() -> None:
    """Enclosure version 2: with the first flash the speed is 0.7 % too low, and its images add less
    than the limit to the squared residuals. The speed was ``measured`` with an error of 3 standard
    uncertainties."""
    result = analyse(CONTACT_V2)
    value = result.quality.values["ball_speed_mps"]
    assert result.fit is not None and result.fit.ok and result.fit.n_positions == 3
    assert value.value is not None and value.uncertainty is not None
    assert value.status == "estimated"
    assert abs(value.value - CONTACT_V2.ball_speed_mps) < 2.0 * value.uncertainty


def test_three_flashes_give_a_measured_speed() -> None:
    result = analyse(AWAY_3)
    assert result.fit is not None and not result.fit.checks.spacing_from_dark
    assert result.quality.values["ball_speed_mps"].status == "measured"


def with_light(shot: FastShot, cameras: str, parts: tuple[float, ...]) -> Pictures:
    """The pictures with a bright bar at each of ``parts`` of the way from the first image (0) to
    the second one (1). A bar does not have the outline of a ball."""
    solution = solve(shot)
    ctx, path = solution.context, solution.candidates[0].path
    assert ctx is not None
    first, second = (path.at(t) for t in sorted({k.event.t for k in solution.candidates[0].checks}))
    images = dict(ctx.pictures.images)
    for cam in cameras:
        view, frame = ctx.views[cam], ctx.pictures.flashes[cam][0].frames[0]
        image = images[cam, frame] = images[cam, frame].copy()
        for part in parts:
            p = first + part * (second - first)
            (x, y), half = np.round(view.project(p)).astype(int), round(0.6 * float(view.radius(p)))
            image[y - 2 * half : y + 2 * half, x - half : x + half] = 140
    return replace(ctx.pictures, images=images)


@pytest.mark.parametrize("cameras", ["a", "ab"])
def test_light_between_two_images_gives_no_speed(cameras: str) -> None:
    """Something bright (the club) covers the places of the ball if an image between the two
    is lost: half of the speed is then possible, and there is no result."""
    fit = solve(AWAY_2, with_light(AWAY_2, cameras, (0.5, 1.5))).result.fit
    assert (fit.status, fit.reason) == ("rejected", "few_images")


def test_one_camera_does_not_exclude_another_spacing() -> None:
    pictures = record_pictures(made(AWAY_2).record, None)
    one = replace(pictures, flashes={"a": pictures.flashes["a"]})
    assert solve(AWAY_2, one).result.fit.status != "ok"


def test_a_picture_that_is_not_sure_does_not_exclude_another_spacing() -> None:
    pictures = replace(record_pictures(made(AWAY_2).record, None), not_sure=("a",))
    assert solve(AWAY_2, pictures).result.fit.reason == "few_images"


# ---------------------------------------------------------------- the club as a ball


def test_a_bounce_needs_images_after_the_bounce() -> None:
    """Images of the club head gave a flat "flight after a bounce" that was at the mat only after
    most of its images: 30 m/s for a ball of 65 m/s."""
    from test_flight_fit import bounce_shot

    s = bounce_shot(14.0, 30.0, 2.0, 0.08)
    solution = solve_shot(s.pictures, s.cameras, s.session, settings=AnalysisSettings())
    c, ctx = solution.candidates[0], solution.context
    assert ctx is not None and not c.path.straight and c.rest is not None
    assert judge(c, (), ctx) is None
    last = max(k.event.t for k in c.checks)
    assert judge(replace(c, begin=last), (), ctx) == "few_images"


def test_a_path_that_skips_each_second_ball_image_is_not_a_result() -> None:
    """The ball images 0 and 2 as the images of two flashes, one after the other: the double speed.
    The ball image between them tells that it is wrong."""
    solution = solve(SLOW_4)
    c, ctx = solution.candidates[0], solution.context
    assert ctx is not None and c.rest is not None
    assert unused_between(ctx.shot, c) is None
    times = sorted({k.event.t for k in c.checks})
    first, third = c.path.at(times[0]), c.path.at(times[2])
    v = (third - first) / (times[1] - times[0])
    fast = replace(c.path, straight=False, t0=times[0], start=first, v=v)
    kept = tuple(k for k in c.checks if k.event.t in times[:2])
    wrong = replace(c, path=fast, rest=None, checks=kept)
    assert unused_between(ctx.shot, wrong) == (times[0], times[1])
    assert judge(wrong, (), ctx) == "image_mismatch"


def test_a_path_with_few_flashes_must_agree_well() -> None:
    solution = solve(AWAY_3)
    c, ctx = solution.candidates[0], solution.context
    assert ctx is not None
    assert judge(c, (), ctx) is None
    limit = ctx.settings.flight_bounce_chi2
    poor = replace(c, path=replace(c.path, chi2=1.5 * limit * c.path.dof))
    assert judge(poor, (), ctx) == "image_mismatch"


def test_a_flash_at_the_launch_shows_the_ball_at_rest() -> None:
    """The first flash is at the launch, and its picture has more flashes: the same images agree
    with a launch one flash later. Then there is no launch time, not one of the two."""
    shot = FastShot(40.0, 16.78, 5.25, 2000, 0.0, 4, distance_m=0.583, seed=1004)
    solution = solve(shot)
    check(shot, solution, 3)
    launch = solution.result.fit.launch_us
    assert launch is None or launch == pytest.approx(LAUNCH_US, abs=60.0)
